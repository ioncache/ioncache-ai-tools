"""Exercise inert archive and release evidence collection with offline sources."""

import base64
import hashlib
import io
import json
from pathlib import Path
import tarfile

import pytest

import npm_review_artifacts as artifacts
import npm_review_inventory as npm
from npm_review_inventory_self_check import commit
from review_setup_self_check import source


def tarball(name, version, extra=()):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as file:
        files = [("package/package.json", json.dumps({"name": name, "version": version}).encode()),
                 ("package/index.js", b"module.exports = 1;\n"), *extra]
        for key, value in files:
            member = key if isinstance(key, tarfile.TarInfo) else tarfile.TarInfo(key)
            member.size = len(value)
            member.mode = 0o755
            file.addfile(member, io.BytesIO(value))
    return buffer.getvalue()


def sri(data):
    return "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()


def descriptor(version, integrity):
    return {"version": version, "resolved": f"{artifacts.REGISTRY}/fixture/-/fixture-{version}.tgz",
            "integrity": integrity}


def lock(desc=None):
    packages = {"": {"name": "consumer", "dependencies": {"fixture": "*"} if desc else {}}}
    if desc:
        packages["node_modules/fixture"] = desc
    return {"lockfileVersion": 3, "packages": packages}


def run_for(source, before, after):
    old = commit(source, {"package-lock.json": lock(before)})
    new = commit(source, {"package-lock.json": lock(after)})
    refs = {"comparison_base": old, "target_tip": old, "head": new}
    directory, data = npm.initialize(source, refs)
    package = next(key for key, row in data["packages"].items() if row["location"] == "node_modules/fixture")
    return directory, refs, package


def test_present_side_retries_interrupted_transfer_then_reuses_verified_bytes(source, monkeypatch):
    payload = tarball("fixture", "1.0.0")
    folder, refs, identity = run_for(source, None, descriptor("1.0.0", sri(payload)))
    calls = []

    def fetch(url, target, limit):
        calls.append(url)
        if len(calls) == 1:
            target.write_bytes(payload[:10])
            raise OSError("fixture transfer stopped")
        target.write_bytes(payload)
        return url

    monkeypatch.setattr(artifacts, "fetch_registry", fetch)
    unavailable = artifacts.prepare(source, folder, refs, identity)
    assert unavailable["artifacts"] == {"before": None}
    assert any("transfer stopped" in gap for gap in unavailable["gaps"])
    first = artifacts.prepare(source, folder, refs, identity)
    assert first["artifacts"]["before"] is None and not first["gaps"]
    assert first["release"]["status"] == "not-applicable"
    copied = Path(first["artifacts"]["after"]["directory"]) / "source" / "package" / "index.js"
    assert copied.read_bytes() == b"module.exports = 1;\n" and not copied.stat().st_mode & 0o111
    again = artifacts.prepare(source, folder, refs, identity)
    assert again["artifacts"]["after"]["reused"] and len(calls) == 2
    copied.write_text("changed inspection copy")
    rejected = artifacts.prepare(source, folder, refs, identity)
    assert any("inspection copies differ" in gap for gap in rejected["gaps"])


@pytest.mark.parametrize("problem", ("identity", "mismatch", "corrupt", "path", "link"))
def test_invalid_artifact_never_publishes_inspection_files(source, monkeypatch, problem):
    link = tarfile.TarInfo("package/link")
    link.type = tarfile.SYMTYPE
    link.linkname = "index.js"
    payload = {
        "identity": tarball("wrong-name", "1.0.0"),
        "mismatch": tarball("fixture", "1.0.0"),
        "corrupt": b"not a gzip archive",
        "path": tarball("fixture", "1.0.0", [("package/../outside.txt", b"fixture")]),
        "link": tarball("fixture", "1.0.0", [(link, b"")]),
    }[problem]
    checksum = sri(b"different artifact") if problem == "mismatch" else sri(payload)
    folder, refs, identity = run_for(source, None, descriptor("1.0.0", checksum))

    def fetch(url, target, limit):
        target.write_bytes(payload)
        return url

    monkeypatch.setattr(artifacts, "fetch_registry", fetch)
    result = artifacts.prepare(source, folder, refs, identity)
    assert "after" not in result["artifacts"] and result["gaps"]
    assert not any(path.is_dir() for path in (folder / "artifacts").iterdir())


def test_invalid_deflate_keeps_the_other_artifact_and_release_evidence(source, monkeypatch):
    malformed = bytes.fromhex("1f8b0800000000000000070000000000000000")
    valid = tarball("fixture", "1.0.0")
    old = descriptor("1.0.0", sri(malformed))
    old["resolved"] = old["resolved"].replace("fixture-1.0.0", "fixture-previous")
    folder, refs, identity = run_for(source, old, descriptor("1.0.0", sri(valid)))

    def fetch(url, target, limit):
        target.write_bytes(malformed if url == old["resolved"] else valid)
        return url

    monkeypatch.setattr(artifacts, "fetch_registry", fetch)
    result = artifacts.prepare(source, folder, refs, identity)
    assert "before" not in result["artifacts"] and result["gaps"][0].startswith("before artifact:")
    assert result["artifacts"]["after"]["observed_integrity"] == sri(valid)
    assert result["release"]["status"] == "not-applicable"
    assert npm.read(Path(result["evidence"]))["gaps"] == result["gaps"]
    assert len([path for path in (folder / "artifacts").iterdir() if path.is_dir()]) == 1


def test_release_pages_keep_prereleases_and_flag_missing_downgrade_notes(tmp_path, monkeypatch):
    files = ["1.0.0", "1.1.0-beta.1", "1.1.0", "1.2.0", "2.0.0"]

    def row(tag):
        return {"tag_name": f"v{tag}", "draft": False, "id": tag,
                "html_url": f"https://github.com/example/project/releases/tag/v{tag}",
                "published_at": "2025-01-01T00:00:00Z", "prerelease": "beta" in tag, "body": "Fixture notes"}

    monkeypatch.setattr(artifacts, "registry_versions", lambda *args: ("https://registry.npmjs.org/fixture", files))
    calls = []

    def pages(args):
        calls.append(args)
        return json.dumps([[row("2.0.0"), row("1.2.0")], [row("1.1.0-beta.1"), row("1.0.0")]]).encode()

    monkeypatch.setattr(artifacts, "command", pages)
    unit = {side: {"name": "fixture", "descriptor": descriptor(version, None)}
            for side, version in (("before", "1.2.0"), ("after", "1.0.0"))}
    result = artifacts.releases(tmp_path, unit, "example/project", True)
    assert result["direction"] == "downgrade" and result["pages"] == 2
    assert [row["tag_name"] for row in result["history"]] == ["v1.1.0-beta.1", "v1.2.0"]
    assert result["status"] == "gap" and "1.1.0" in result["gaps"][0]
    assert "--paginate" in calls[0] and "--slurp" in calls[0]


def test_shared_repository_uses_only_release_tags_bound_to_the_package(tmp_path, monkeypatch):
    def row(tag):
        return {"tag_name": tag, "draft": False, "id": tag, "html_url": f"https://example.com/{tag}",
                "published_at": "2025-01-01T00:00:00Z", "prerelease": False, "body": tag}

    monkeypatch.setattr(artifacts, "registry_versions", lambda *_: ("registry", ["1.0.0", "1.1.0", "1.2.0"]))
    monkeypatch.setattr(artifacts, "release_pages", lambda *_: (
        "releases", [[row("v1.1.0"), row("fixture@1.1.0"), row("v1.2.0")]]))
    unit = {side: {"name": "fixture", "descriptor": descriptor(version, None)}
            for side, version in (("before", "1.0.0"), ("after", "1.2.0"))}
    result = artifacts.releases(tmp_path, unit, "example/project")
    assert [item["body"] for item in result["history"]] == ["fixture@1.1.0"]
    assert result["status"] == "gap"
    assert any("1.2.0" in gap for gap in result["gaps"])


def test_release_lookup_does_not_send_non_registry_package_names(tmp_path, monkeypatch):
    monkeypatch.setattr(artifacts, "registry_versions", lambda *args: pytest.fail("Unexpected registry lookup"))
    unit = {side: {"name": "private", "descriptor": {"version": version,
                                                   "resolved": "https://packages.invalid/private.tgz"}}
            for side, version in (("before", "1.0.0"), ("after", "1.1.0"))}
    with pytest.raises(ValueError, match="not a supported public npm registry URL"):
        artifacts.releases(tmp_path, unit, "example/project")


def test_failed_refresh_never_reuses_old_release_evidence_as_complete(tmp_path, monkeypatch):
    old = {"status": "complete", "history": ["old notes"]}
    fresh = {"status": "complete", "history": ["revised notes"]}
    results = iter([old, OSError("upstream unavailable"), fresh])

    def release(*args):
        result = next(results)
        if isinstance(result, OSError):
            raise result
        return result

    monkeypatch.setattr(artifacts, "releases", release)
    args = (tmp_path, {}, "unit", "example/project")
    assert artifacts.release_evidence(*args, refresh=False) == old
    with pytest.raises(OSError, match="upstream unavailable"):
        artifacts.release_evidence(*args, refresh=True)
    path, = tmp_path.glob("*-releases.json")
    assert npm.read(path)["release"] == old
    assert artifacts.release_evidence(*args, refresh=False) == fresh
    assert artifacts.release_evidence(*args, refresh=False) == fresh
