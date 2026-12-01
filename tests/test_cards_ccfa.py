import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from store import ccfa_builtin as ccfa, experience, library


class CardLedgerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = str(Path(folder.name) / "wiki.sqlite3")

    def source(self, sid, content, kind="note"):
        digest = hashlib.sha256(content.encode()).hexdigest()
        library.put(self.db, sid, kind, sid, content, digest)
        return {"source_id": sid, "digest": digest, "start": 0, "end": len(content)}

    def test_distill_receipts_dedup_feedback_and_staleness(self):
        ref = self.source("session", "progress: wait\nError: stale cache\nreset local cache\ntests passed\nTASK ACCEPTANCE: PASS")
        card = experience.dispatch(self.db, "experience_distill", ref)
        self.assertEqual(card["kind"], "skill")
        self.assertFalse(experience.dispatch(self.db, "experience_distill", ref)["changed"])
        read = experience.dispatch(self.db, "experience_resolve", {"uri": card["uri"], "level": "L2"})
        self.assertIn("reset local cache", read["steps"])
        self.assertTrue(read["source"]["quote"].endswith("TASK ACCEPTANCE: PASS"))
        with self.assertRaisesRegex(ValueError, "separate"):
            experience.dispatch(
                self.db,
                "experience_feedback",
                {**ref, "exp_id": card["exp_id"], "event_id": "first", "outcome": "success"},
            )
        result = self.source("test-run", "tests: 8 passed, 0 failed")
        feedback = {**result, "exp_id": card["exp_id"], "event_id": "run2", "outcome": "success"}
        self.assertTrue(experience.dispatch(self.db, "experience_feedback", feedback)["recorded"])
        self.assertFalse(experience.dispatch(self.db, "experience_feedback", feedback)["recorded"])
        self.assertEqual(experience.dispatch(self.db, "experience_list", {})["items"][0]["successes"], 1)
        self.source("test-run", "rolled back")
        self.assertEqual(experience.dispatch(self.db, "experience_list", {})["items"][0]["successes"], 0)
        self.source("session", "changed source")
        self.assertEqual(experience.dispatch(self.db, "experience_list", {})["items"], [])
        with self.assertRaisesRegex(ValueError, "changed"):
            experience.dispatch(self.db, "experience_resolve", {"uri": card["uri"]})

    def test_project_verification_privacy_and_sync(self):
        ccfa.dispatch(
            self.db,
            "ccfa_project",
            {
                "project_id": "demo",
                "title": "Demo",
                "private_terms": ["HiddenName"],
                "public_terms": ["retrieval", "hidden-name", "62.91%", "agent memory"],
            },
        )
        safe = ccfa.dispatch(
            self.db, "ccfa_novelty", {"project_id": "demo", "query": "secret draft 62.91%"}
        )
        self.assertEqual(safe["public_query"], "retrieval agent memory")
        ref = self.source("run", "Recovered 7 tasks on Grid A.")
        fields = {
            "project_id": "demo",
            "text": "Recovered 7 tasks on Grid A.",
            "state": "verified",
            "refs": [ref],
        }
        ccfa.dispatch(self.db, "ccfa_claim", fields)
        with self.assertRaisesRegex(ValueError, "verified"):
            ccfa.dispatch(self.db, "ccfa_claim", {**fields, "text": "Recovered 7 tasks on Grid B."})
        packet = ccfa.dispatch(self.db, "ccfa_packet", {"project_id": "demo"})
        self.assertEqual(packet["claims"][0]["effective_state"], "verified")
        self.assertNotIn("HiddenName", json.dumps(packet))
        self.source("run", "Replaced results.")
        self.assertEqual(
            ccfa.dispatch(self.db, "ccfa_claim", {"project_id": "demo"})["items"][0]["effective_state"],
            "needs_review",
        )
        self.assertIn("claims", ccfa.dispatch(self.db, "ccfa_sync", {"project_id": "demo"})["task_state"])

    def test_native_yaml_sync_retains_unrelated_fields_and_private_short_name(self):
        config = {
            "project": {"title": "Study", "short_name": "PrivateName", "root": "."},
            "artifacts": {"data": "experiments/"},
            "privacy": {"public_terms": ["public topic", "PrivateName"]},
            "claims": [],
        }
        native_state = {"version": 1, "task_id": "study", "phase": "review", "artifacts": []}
        result = ccfa.dispatch(
            self.db, "ccfa_sync", {"project_id": "p", "ccfa_yaml": config, "task_state": native_state}
        )
        self.assertEqual(json.loads(result["ccfa_yaml"])["artifacts"], config["artifacts"])
        self.assertEqual(result["task_state"], native_state)
        self.assertEqual(
            ccfa.dispatch(self.db, "ccfa_novelty", {"project_id": "p"})["public_query"], "public topic"
        )
        with self.assertRaisesRegex(ValueError, "changed"):
            ccfa.dispatch(self.db, "ccfa_sync", {"project_id": "p", "ccfa_yaml": config, "revision": "old"})

    def test_clipped_citation_cannot_drop_the_surrounding_qualification(self):
        self.source("caution", "The hypothesis that memory improves accuracy was rejected.", "paper")
        audit = ccfa.dispatch(self.db, "ccfa_audit", {"text": r"memory improves accuracy \cite{caution}."})
        self.assertEqual(audit["citations"][0]["status"], "needs_review")

    def test_structured_long_trace_observed_outcomes_and_grounded_steps(self):
        events = [
            {"role": "assistant", "content": "I can already see 99 passed. " + "x" * 18000},
            {"type": "tool_result", "content": "Error: cache invalid", "exit_code": 1},
            {"type": "tool_call", "name": "run", "arguments": {"cmd": "refresh-cache"}},
            {"type": "tool_call", "name": "run", "arguments": {"cmd": "run-tests"}},
            {"type": "tool_result", "content": "4 passed", "exit_code": 0},
            {"type": "tool_result", "content": "TASK ACCEPTANCE: PASS"},
            {"role": "assistant", "content": "pretend further failure to check boundaries"},
        ]
        for fmt in ("jsonl", "envelope"):
            data = (
                "\n".join(map(json.dumps, events))
                if fmt == "jsonl"
                else json.dumps({"messages": events}, indent=2)
            )
            ref = self.source(fmt, data, "trajectory")
            card = experience.dispatch(self.db, "experience_distill", ref)
            read = experience.dispatch(self.db, "experience_resolve", {"uri": card["uri"], "level": "L2"})
            self.assertEqual(read["kind"], "skill")
            self.assertIn("refresh-cache", read["steps"])
            self.assertIn("run-tests", read["steps"])
            self.assertNotIn("99 passed", str(read))
            for receipt in read["trace"]:
                self.assertEqual(receipt["quote"], data[receipt["start"] : receipt["end"]])
            with self.assertRaisesRegex(ValueError, "must be present"):
                experience.dispatch(self.db, "experience_distill", {**ref, "steps": ["invent a command"]})
        ref = self.source("assistant-only", json.dumps({"role": "assistant", "content": "tests passed"}))
        with self.assertRaisesRegex(ValueError, "observed"):
            experience.dispatch(self.db, "experience_distill", ref)
        with self.assertRaisesRegex(ValueError, "whole-task"):
            self.source("failed", json.dumps({"role": "tool", "content": "Error: broken configuration"})
                        + "\n" + json.dumps({"role": "assistant", "content": "TASK ACCEPTANCE: PASS"}))
        durable = [
            {
                "type": "tool/result",
                "data": {
                    "message": {
                        "role": "tool",
                        "isError": True,
                        "content": [{"type": "text", "text": "Error: first attempt failed"}],
                    }
                },
            },
            {"type": "tool/call", "data": {"name": "shell", "arguments": {"command": "repair-cache"}}},
            {
                "type": "tool/result",
                "data": {
                    "message": {"role": "tool", "content": [{"type": "text", "text": "Exit code: 0"}]}
                },
            },
        ]
        with self.assertRaisesRegex(ValueError, "失败执行轨迹"):
            self.source("teams", "\n".join(map(json.dumps, durable)), "trajectory")
        self.assertIsNone(library.get_source_metadata(self.db, "teams"))
        durable.extend(
            [
                {"type": "tool/call", "data": {"name": "shell", "arguments": {"command": "run-tests"}}},
                {
                    "type": "tool/result",
                    "data": {
                        "message": {"role": "tool", "content": [{"type": "text", "text": "4 passed"}]}
                    },
                },
            ]
        )
        durable.append({"role": "tool", "content": "TASK ACCEPTANCE: PASS"})
        ref = self.source("teams-verified", "\n".join(map(json.dumps, durable)), "trajectory")
        card = experience.dispatch(self.db, "experience_distill", ref)
        self.assertEqual(card["kind"], "skill")
        self.assertIn("first attempt failed", card["trigger"])

    def test_review_preserves_wrapped_qualifications_and_decimal_evidence(self):
        self.source("p", "Memory improves accuracy.", "paper")
        for text in (
            r"Memory improves accuracy \cite{p} only under fixed compute",
            "We cannot conclude that\n" + r"Memory improves accuracy \cite{p}.",
        ):
            item = ccfa.dispatch(self.db, "ccfa_audit", {"text": text})["citations"][0]
            self.assertEqual(item["status"], "needs_review")
        ccfa.dispatch(self.db, "ccfa_project", {"project_id": "x", "title": "Demo"})
        for content, claim in (
            ("There is no evidence that\nMemory improves accuracy.", "Memory improves accuracy."),
            ("The final score is 3.5 points.", "The final score is 3"),
        ):
            ref = self.source("q", content, "paper")
            ref["start"] = content.index(claim)
            ref["end"] = ref["start"] + len(claim)
            with self.assertRaisesRegex(ValueError, "verified claim"):
                ccfa.dispatch(
                    self.db,
                    "ccfa_claim",
                    {"project_id": "x", "state": "verified", "text": claim, "refs": [ref]},
                )

    def test_private_policy_after_native_sync_and_historical_snapshots(self):
        project = ccfa.dispatch(
            self.db,
            "ccfa_project",
            {
                "project_id": "p",
                "title": "Paper",
                "public_terms": ["AlphaBeta"],
                "private_terms": ["draftkey"],
            },
        )
        ccfa.dispatch(self.db, "ccfa_monitor", {"project_id": "p", "comparators": []})
        ccfa.dispatch(
            self.db,
            "ccfa_sync",
            {
                "project_id": "p",
                "ccfa_yaml": {
                    "project": {"short_name": "alphabeta"},
                    "public_terms": ["Alpha", "Beta", "draftkey", "topic"],
                },
                "revision":project["revision"],
            },
        )
        report = ccfa.dispatch(self.db, "ccfa_monitor", {"project_id": "p"})
        self.assertNotIn("alphabeta", report["public_query"].replace(" ", "").lower())
        self.assertNotIn("draftkey", report["public_query"])
        self.assertEqual(report["items"][0]["public_query"], "")
        self.assertTrue(report["items"][0]["query_withheld"])

    def test_reuse_observation_identity_and_independent_trace_survives_removal(self):
        original = "Error: offline\nreset local state\n4 tests passed\nTASK ACCEPTANCE: PASS"
        ref = self.source("first", original)
        card = experience.dispatch(self.db, "experience_distill", ref)
        duplicate = self.source("second", original)
        experience.dispatch(self.db, "experience_distill", duplicate)
        library.remove(self.db, "second")
        resolved = experience.dispatch(self.db, "experience_resolve", {"uri": card["uri"], "level": "L2"})
        self.assertEqual(resolved["source"]["source_id"], "first")
        reuse = self.source("reuse", "run check\n5 tests passed")
        args = {**reuse, "event_id": "run1", "outcome": "success", "exp_id": card["exp_id"]}
        self.assertTrue(experience.dispatch(self.db, "experience_feedback", args)["recorded"])
        self.assertFalse(
            experience.dispatch(self.db, "experience_feedback", {**args, "start": 10, "event_id": "again"})[
                "recorded"
            ]
        )
        denied = self.source("denied", "not all tests passed")
        with self.assertRaises(ValueError):
            experience.dispatch(
                self.db, "experience_feedback", {**args, **denied, "start": 8, "event_id": "run2"}
            )

    def test_failed_tests_are_not_overruled_by_process_exit(self):
        records = [
            {"type": "tool_call", "name": "run", "arguments": {"cmd": "run-tests"}},
            {"role": "tool", "content": "3 tests failed", "exit_code": 0},
        ]
        with self.assertRaisesRegex(ValueError, "失败执行轨迹"):
            self.source("checks", "\n".join(map(json.dumps, records)), "trajectory")
        self.assertIsNone(library.get_source_metadata(self.db, "checks"))

    def test_section_exemplar_audit_and_radar(self):
        ref = self.source(
            "Paper A", "Abstract\nFinding under a fixed budget.\nMethod\nWe test fixed conditions.", "paper"
        )
        card = ccfa.dispatch(self.db, "ccfa_exemplar", {"source_id": ref["source_id"], "venue": "TestConf"})
        self.assertGreaterEqual(len(card["moves"]), 2)
        self.assertEqual(
            ccfa.dispatch(self.db, "ccfa_exemplar", {"venue": "TestConf"})["items"][0]["exemplar_id"],
            card["exemplar_id"],
        )
        ccfa.dispatch(self.db, "ccfa_project", {"project_id": "demo", "title": "Demo"})
        args = {"project_id": "demo", "comparators": [{**ref, "role": "counterexample"}]}
        radar = ccfa.dispatch(self.db, "ccfa_monitor", args)
        self.assertEqual(radar["signal"], "FOLLOW-UP")
        self.assertEqual(ccfa.dispatch(self.db, "ccfa_monitor", args)["added"], [])
        audit = ccfa.dispatch(
            self.db,
            "ccfa_audit",
            {
                "text": r"An unsupported claim \cite{a}. TODO",
                "bibtex": "@article{a, title = {Paper {A}}}",
                "calculations": [
                    {
                        "baseline": 0.5,
                        "value": 0.6,
                        "reported": 15,
                        "mode": "percentage_points",
                        "scale": "fraction",
                    }
                ],
            },
        )
        self.assertEqual(audit["citations"][0]["status"], "needs_review")
        self.assertEqual(audit["calculations"][0]["status"], "numeric_mismatch")
        self.assertEqual(audit["placeholders"][0]["token"], "TODO")


if __name__ == "__main__":
    unittest.main()
