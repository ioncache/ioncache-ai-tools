"""Focused timing provenance and compact-display regressions."""

import unittest

import review_timing as timing


class ReviewTimingTests(unittest.TestCase):
    def document(self):
        return {"schema": 1, "review": "offline", "agents": [], "stages": [], "waits": [],
                "started": {"at": "2026-11-28T12:00:00Z", "source": "Fixture"},
                "finished": {"at": "2026-11-28T12:01:00Z", "source": "Fixture"},
                "limitations": []}

    def test_compact_partial_window_caveat_is_not_hidden_by_an_earlier_limitation(self):
        document = self.document()
        document["limitations"] = [
            "Native queueing was not exposed.",
            "Observed window excludes earlier setup.",
            "One native identity is unavailable.",
        ]
        report = timing.project(document)
        compact = timing.render(report)
        self.assertIn("Observed window excludes earlier setup.", compact)
        self.assertIn("Native queueing was not exposed.", compact)
        self.assertIn("1 more retained", compact)

    def test_sidecar_cannot_self_attest_finalization(self):
        document = self.document()
        document["finalization"] = {"kind": "replayed-run-log", "identity": "invented"}
        document["run_outcome"] = "complete"
        report = timing.project(document)
        self.assertFalse(report["finalization_verified"])
        self.assertIsNone(report["finalization"])
        self.assertIsNone(report["run_outcome"])
        self.assertIn("Legacy/unverified timing", timing.render(report))
        self.assertEqual(report["seconds"], 60)

    def test_canonical_reviewers_keep_native_and_observed_time_basis_separate(self):
        document = self.document()
        document["agents"] = [
            {"id": "first", "role": "category-reviewer", "status": "completed",
             "started": {**document["started"], "kind": "observation"},
             "finished": {**document["finished"], "kind": "native"}},
            {"id": "judge", "role": "merge-adjudicator", "status": "completed",
             "duration": {"seconds": 90, "source": "Native duration fixture"}},
        ]
        report = timing.project(document)
        self.assertEqual(report["longest_reviewer_seconds"], 60)
        self.assertEqual(report["agents"][0]["started_evidence"]["kind"], "observation")
        self.assertEqual(report["agents"][0]["finished_evidence"]["kind"], "native")
        self.assertIn("observation/native", timing.render(report, details=True))
        self.assertEqual(report["agents"][1]["elapsed_seconds"], 90)

    def test_malformed_legacy_timestamp_basis_does_not_break_detailed_inspection(self):
        document = self.document()
        document["agents"] = [{"id": "legacy", "role": "reviewer", "started": "bad timestamp",
                               "finished": {**document["finished"], "kind": ["invalid"]}}]
        report = timing.project(document)
        self.assertIsNone(report["agents"][0]["elapsed_seconds"])
        self.assertIn("legacy/unspecified", timing.render(report, details=True))


if __name__ == "__main__":
    unittest.main()
