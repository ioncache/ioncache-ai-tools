"""Offline native stack API and recovery checks."""

import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import development_manifest as plan
import development_jobs as jobs
import development_stacks as stacks
import development_run as run


class NativeStackTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.receipt = Path(self.directory.name) / "stack.json"
        self.pulls = {}
        self.members = []
        self.mutations = []
        self.queued = set()
        for number in (1, 2, 3):
            self.pulls[number] = {
                "number": number, "state": "open", "merged_at": None, "draft": True,
                "head": {"ref": f"feature-{number}", "sha": str(number) * 40,
                         "repo": {"id": 5, "full_name": "owner/project"}},
                "base": {"ref": "main" if number == 1 else f"feature-{number - 1}",
                         "repo": {"id": 5, "full_name": "owner/project"}},
            }
        self.candidates = [{"number": n, "branch": f"feature-{n}", "commit": str(n) * 40}
                           for n in (1, 2, 3)]
        self.addCleanup(patch.stopall)
        patch.object(stacks, "api", side_effect=self.api).start()

    def detail(self):
        return {"number": 9, "base": {"ref": "main"},
                "pull_requests": [copy.deepcopy(self.pulls[n]) for n in self.members]}

    def api(self, endpoint, *, data=None):
        if endpoint == "graphql":
            number = data["variables"]["number"]
            return {"data": {"repository": {"pullRequest": {
                "headRefOid": self.pulls[number]["head"]["sha"], "autoMergeRequest": None,
                "mergeQueueEntry": {"id": "queued"} if number in self.queued else None}}}}
        route = endpoint.removeprefix("repos/owner/project")
        if data is not None:
            self.mutations.append((route, data))
            if route == "/stacks":
                self.members = data["pull_requests"]
            elif route == "/stacks/9/add":
                self.members += data["pull_requests"]
            else:
                self.fail(f"Unexpected mutation: {route}")
            return self.detail()
        if route in ("", "/stacks?per_page=1"):
            return {} if route == "" else []
        if route.startswith("/pulls/"):
            return copy.deepcopy(self.pulls[int(route.split("/")[-1])])
        if route.startswith("/git/ref/heads/"):
            branch = route.removeprefix("/git/ref/heads/")
            pull = next(value for value in self.pulls.values() if value["head"]["ref"] == branch)
            return {"object": {"sha": pull["head"]["sha"]}}
        if route.startswith("/stacks?pull_request="):
            number = int(route.split("=")[1])
            return [self.detail()] if number in self.members else []
        if route == "/stacks/9":
            return self.detail()
        self.fail(f"Unexpected API route: {endpoint}")

    def link(self, candidates=None):
        return stacks.link("owner/project", candidates or self.candidates, "main", self.receipt)

    def test_create_verify_and_retry_without_duplicate_mutation(self):
        receipt = self.link()
        self.assertEqual(receipt["tool"], "github-rest")
        self.assertEqual(self.members, [1, 2, 3])
        self.assertEqual(json.loads(self.receipt.read_bytes())["after"]["number"], 9)
        self.link()
        self.assertEqual(self.mutations, [("/stacks", {"pull_requests": [1, 2, 3]})])

    def test_append_preserves_merged_members_and_stack_number(self):
        self.members = [1, 2]
        self.pulls[1].update(state="closed", merged_at="2026-07-01")
        self.link()
        self.assertEqual(self.members, [1, 2, 3])
        self.assertEqual(self.mutations, [("/stacks/9/add", {"pull_requests": [3]})])

    def test_non_top_recheck_preserves_complete_membership(self):
        self.members = [1, 2, 3]
        self.link(self.candidates[:2])
        self.assertEqual(self.members, [1, 2, 3])
        self.assertEqual(self.mutations, [])

    def test_queue_blocks_mutation_then_recovery_can_continue(self):
        self.queued.add(2)
        with self.assertRaisesRegex(plan.ManifestError, "merging or queued"):
            self.link()
        self.assertEqual(self.mutations, [])
        self.queued.clear()
        self.link()
        self.assertEqual(self.members, [1, 2, 3])

    def test_wrong_branch_fork_and_closed_pr_never_mutate(self):
        for field, replacement in (("ref", "foreign"), ("repo", {"id": 8})):
            with self.subTest(field=field):
                original = copy.deepcopy(self.pulls[2]["head"])
                self.pulls[2]["head"][field] = replacement
                with self.assertRaises(plan.ManifestError):
                    self.link()
                self.pulls[2]["head"] = original
        self.pulls[2]["state"] = "closed"
        with self.assertRaisesRegex(plan.ManifestError, "Closed-unmerged"):
            self.link()
        self.assertEqual(self.mutations, [])

    def test_api_errors_are_not_unavailable_fallbacks(self):
        with patch.object(stacks, "api", side_effect=plan.ManifestError("HTTP 403")):
            with self.assertRaisesRegex(plan.ManifestError, "403"):
                self.link()
        self.assertEqual(self.mutations, [])

    def test_concurrent_head_change_requires_fresh_inspection(self):
        original = stacks.snapshot
        count = 0

        def changed(*args):
            nonlocal count
            result = original(*args)
            count += 1
            if count == 1:
                self.pulls[2]["draft"] = False
            return result

        with patch.object(stacks, "snapshot", side_effect=changed):
            with self.assertRaisesRegex(plan.ManifestError, "changed before linking"):
                self.link()
        self.assertEqual(self.mutations, [])
        self.assertTrue(self.receipt.exists())
        self.link()
        self.assertEqual(self.members, [1, 2, 3])

    def test_lost_reply_reuses_observed_membership(self):
        original = self.api

        def lost(endpoint, *, data=None):
            value = original(endpoint, data=data)
            if endpoint.endswith("/stacks") and data is not None:
                raise OSError("reply lost")
            return value

        with patch.object(stacks, "api", side_effect=lost):
            with self.assertRaisesRegex(OSError, "reply lost"):
                self.link()
        self.link()
        self.assertEqual(len(self.mutations), 1)

    def test_opt_out_leaves_chain_without_api_calls(self):
        from types import SimpleNamespace

        state = {"manifest": {"permissions": {"push": True, "pull_requests": True}}}
        with patch("development_run.permission"), patch.object(stacks, "api") as remote:
            result = stacks.execute(state, {"role": "draft"}, SimpleNamespace(
                catalog={stacks.FEATURE}, disabled={stacks.FEATURE}), "unused")
        self.assertEqual(result["tool"], "branches")
        self.assertFalse(result["available"])
        remote.assert_not_called()

    def test_enabled_publication_assignment_links_its_published_predecessors(self):
        state = {"store": self.directory.name, "lifecycle": 2,
                 "manifest": {"repository": {"url": "https://github.com/owner/project"},
                              "permissions": {"push": False, "create_pr": True, "mark_ready": True},
                              "prs": [{"id": f"pr-{number}", "branch": f"feature-{number}",
                                       "target": "main" if number == 1 else f"feature-{number - 1}",
                                       "dependencies": [] if number == 1 else [f"pr-{number - 1}"]}
                                      for number in (1, 2, 3)]},
                 "prs": {f"pr-{number}": {
                     "url": f"https://github.com/owner/project/pull/{number}",
                     "commit": "f" * 40, "published": {"commit": str(number) * 40}}
                         for number in (1, 2, 3)}}
        assignment = {"id": "owned-publication", "pr": "pr-3", "role": "draft",
                      "root": self.directory.name}
        settings = SimpleNamespace(catalog={stacks.FEATURE}, disabled=set())
        url = "https://github.com/owner/project/pull/3"
        with self.assertRaisesRegex(plan.ManifestError, "push was not approved"):
            stacks.execute(state, assignment, settings, url)
        self.assertEqual(self.mutations, [])
        state["manifest"]["permissions"]["push"] = True
        before = copy.deepcopy(state)
        with patch.object(run, "git", return_value="3" * 40) as git:
            for role in ("draft", "publish", "ready"):
                assignment["role"] = role
                result = stacks.execute(state, assignment, settings, url)
                self.assertEqual(result["tool"], "github-rest")
                self.assertTrue(result["available"])
            self.assertEqual(git.call_count, 3)
            git.assert_called_with(Path(self.directory.name), "rev-parse", "HEAD")
        self.assertEqual(self.members, [1, 2, 3])
        self.assertEqual(self.mutations, [("/stacks", {"pull_requests": [1, 2, 3]})])
        self.assertEqual(state, before)
        receipts = list((Path(self.directory.name) / "operations" / assignment["id"]).glob("stack-*.json"))
        self.assertEqual(len(receipts), 3)
        self.assertTrue(all(json.loads(path.read_bytes())["after"]["number"] == 9 for path in receipts))

    def test_publication_accepts_native_receipts_and_retains_legacy_readability(self):
        assignment = {"pr_stack": {"parent": "lower"}}
        data = {"commit": "a" * 40, "url": "https://github.com/owner/project/pull/2",
                "evidence": "Observed publication", "state": "draft",
                "base_branch": "feature-1", "base_commit": "1" * 40}
        for tool in ("github-rest", "gh-stack"):
            data["stack"] = {"tool": tool, "available": True, "evidence": "Observed stack membership"}
            jobs.validate_data(assignment, "draft", data)
        data["stack"] = {"tool": "branches", "available": True, "evidence": "Contradictory fallback"}
        with self.assertRaisesRegex(ValueError, "stack-receipt"):
            jobs.validate_data(assignment, "draft", data)
        data["stack"]["available"] = False
        jobs.validate_data(assignment, "draft", data)


if __name__ == "__main__":
    unittest.main()
