"""Verify exact prompt envelope bytes for nested fences and supported delivery."""

import json

import pytest

import prompt_output as output


@pytest.mark.parametrize(("content", "expected"), [
    (b"", b"```markdown\n```\n"),
    (b"  line  ", b"```markdown\n  line  \n```\n"),
    (b"---\r\nname: example\r\n---\r\n\r\n", b"```markdown\n---\r\nname: example\r\n---\r\n\r\n```\n"),
    (b"```py\npass\n```\n```` in text\n", b"`````markdown\n```py\npass\n```\n```` in text\n`````\n"),
])
def test_render_preserves_prompt_and_handles_nested_fences(content, expected):
    assert output.render(content) == expected
    assert output.render(expected, already_rendered=True) == expected


def test_already_rendered_does_not_accept_wrapper_prose_or_two_blocks():
    with pytest.raises(ValueError, match="one outer block"):
        output.render(b"```markdown\ny\n```\n```markdown\nz\n```\n", already_rendered=True)
    with pytest.raises(ValueError, match="start with one"):
        output.render(b"Intro\n```markdown\ny\n```\n", already_rendered=True)


def test_display_payload_and_file_destination_preserve_the_same_content(tmp_path, monkeypatch, capsysbinary):
    monkeypatch.setattr(output.plugin_config, "enabled", lambda *_: True)
    raw = tmp_path / "input"
    raw.write_bytes(b"---\nname: fixture\n---\n\n \n")
    destination = tmp_path / "explicit.prompt.md"
    args = ["--input", str(raw), "--destination", str(destination)]
    assert output.main(args) == 0
    assert destination.read_bytes() == raw.read_bytes()
    assert capsysbinary.readouterr().out == output.render(raw.read_bytes())
    assert output.main(args) == 2
    capsysbinary.readouterr()
    assert output.main(["--display", "--base64", "YQo="]) == 0
    assert json.loads(capsysbinary.readouterr().out)["markdown"] == "```markdown\na\n```\n"
    monkeypatch.setattr(output.plugin_config, "enabled", lambda *_: False)
    assert output.main(["--input", str(raw)]) == 2
    result = capsysbinary.readouterr()
    assert not result.out and b"manual Markdown envelope" in result.err
