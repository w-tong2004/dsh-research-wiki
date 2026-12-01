import concurrent.futures
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest

from store import ccfa_builtin, experience, library, search_v1, workspace, workspace_migrate


class CurationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = str(self.root / "master.sqlite3")

    def source(self, ident, text, kind):
        digest = hashlib.sha256(text.encode()).hexdigest()
        library.put(self.db, ident, kind, ident, text, digest)
        return {"source_id": ident, "digest": digest, "start": 0, "end": len(text)}

    def card(self):
        grade = json.dumps({"instance_id": "case42", "resolved": True})
        ref = self.source("trusted", grade, "trajectory")
        return experience.dispatch(self.db, "experience_distill", ref)

    def call(self, action, args):
        return experience.dispatch(self.db, action, args)

    def test_external_failure_idempotency_and_no_source_write(self):
        card = self.card()
        feedback = {
            "exp_id": card["exp_id"],
            "event_id": "attempt-9",
            "outcome": "failure",
            "external_run_id": "experiments/ablations/run-9",
            "reason": "The quota was exhausted.",
        }
        self.assertTrue(self.call("experience_feedback", feedback)["recorded"])
        self.assertFalse(self.call("experience_feedback", feedback)["recorded"])
        self.assertFalse(self.call("experience_feedback", {**feedback, "event_id": "retry"})["recorded"])
        for update in (
            {"outcome": "success"},
            {"source_id": "hidden"},
            {"external_run_id": "other"},
            {"reason": "changed"},
        ):
            with self.assertRaises(ValueError):
                self.call("experience_feedback", {**feedback, **update})
        listed = self.call("experience_list", {})["items"][0]
        self.assertEqual((listed["outcomes"], listed["successes"], listed["external_failures"]), (1, 0, 1))
        detail = self.call("experience_resolve", {"uri": card["uri"], "level": "L2"})
        self.assertEqual(detail["external_feedback"][0]["external_run_id"], feedback["external_run_id"])
        self.assertEqual(self.call("experience_list", {"query": feedback["external_run_id"]})["total"], 0)
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM sources").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT count(*) FROM wiki_experience_feedback").fetchone()[0], 0)

    def test_concurrent_boundary_update_deactivation_and_recovery(self):
        card = self.card()
        gate = threading.Barrier(2)

        def edit(value):
            gate.wait()
            try:
                return self.call(
                    "experience_update",
                    {"exp_id": card["exp_id"], "failure_boundary": value, "revision": card["revision"]},
                )
            except ValueError as error:
                self.assertIn("changed", str(error))
                return None

        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            changed = [r for r in pool.map(edit, ("Only group A", "Only group B")) if r]
        self.assertEqual(len(changed), 1)
        self.assertEqual(
            self.call("experience_resolve", {"uri": card["uri"]})["failure_boundary"],
            changed[0]["failure_boundary"],
        )
        self.call(
            "experience_feedback",
            {
                "exp_id": card["exp_id"],
                "outcome": "failure",
                "event_id": "outside-1",
                "external_run_id": "isolated/42",
            },
        )
        latest = self.call("experience_resolve", {"uri": card["uri"]})
        disabled = self.call(
            "experience_update",
            {"exp_id": card["exp_id"], "deactivate": True, "revision": latest["revision"]},
        )
        self.assertEqual(disabled["status"], "inactive")
        self.assertEqual(self.call("experience_list", {})["total"], 0)
        item = self.call("experience_list", {"include_inactive": True})["items"][0]
        self.assertEqual(item["revision"], disabled["revision"])
        with self.assertRaisesRegex(ValueError, "superseded"):
            self.call("experience_resolve", {"uri": card["uri"]})
        self.assertEqual(search_v1.search(self.db, "case42", scope="experience", mode="keyword")["hits"], [])
        recovered = self.root / "old.sqlite3"
        workspace_migrate.rollback(self.db, recovered)
        promoted = self.root / "again.sqlite3"
        workspace_migrate.migrate(recovered, promoted, self.root / "backup.sqlite3")
        items = experience.dispatch(str(promoted), "experience_list", {"include_inactive": True})["items"]
        self.assertEqual(
            (items[0]["exp_id"], items[0]["failure_boundary"], items[0]["status"]),
            (card["exp_id"], changed[0]["failure_boundary"], "inactive"),
        )
        self.assertEqual(items[0]["external_failures"], 1)
        with closing(sqlite3.connect(promoted)) as conn:
            self.assertEqual(
                conn.execute("SELECT external_run_id FROM workspace_external_feedback").fetchone()[0],
                "isolated/42",
            )

    def test_claim_relations_preserve_original_and_distinguish_conflict(self):
        ident = "research"
        support = self.source("positive", "It works.", "paper")
        limit = self.source("qualification", "Only under these conditions.", "paper")
        contra = self.source("opposed", "It does not work.", "paper")
        ccfa_builtin.dispatch(self.db, "ccfa_project", {"project_id": ident, "title": "Topic"})
        fields = {"project_id": ident, "text": "It works.", "state": "verified"}
        for refs in (
            [{**support, "relation": "limits"}],
            [{**support, "relation": "contradicts"}],
            [{**support, "relation": "typo"}],
        ):
            with self.assertRaises(ValueError):
                ccfa_builtin.dispatch(self.db, "ccfa_claim", {**fields, "refs": refs})
        ccfa_builtin.dispatch(
            self.db,
            "ccfa_claim",
            {
                **fields,
                "refs": [support, {**limit, "relation": "limits"}, {**contra, "relation": "contradicts"}],
            },
        )
        saved = ccfa_builtin.dispatch(self.db, "ccfa_claim", {"project_id": ident})["items"][0]
        self.assertEqual([r["relation"] for r in saved["refs"]], ["supports", "limits", "contradicts"])
        self.assertTrue(saved["has_conflicting_evidence"])
        self.assertEqual(saved["effective_state"], "needs_review")
        export = workspace.dispatch(
            self.db, "archive_export", {"kind": "project_state", "project_id": ident, "format": "csv"}
        )
        self.assertIn("contradicts", export["content"])
        with closing(sqlite3.connect(self.db)) as conn, conn:
            refs = [{k: v for k, v in saved["refs"][0].items() if k != "relation"}]
            conn.execute("UPDATE ccfa_claim_ledger SET linked_refs_json=?", (json.dumps(refs),))
        old = ccfa_builtin.dispatch(self.db, "ccfa_claim", {"project_id": ident})["items"][0]
        self.assertEqual((old["refs"][0]["relation"], old["effective_state"]), ("supports", "verified"))

    def test_v4_safe_additive_upgrade(self):
        card = self.card()
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("DROP TABLE workspace_external_feedback")
            conn.execute("DROP TABLE workspace_experience_policy")
            conn.execute("PRAGMA user_version=4")
            original = conn.execute("SELECT value FROM workspace_meta WHERE key='library_uuid'").fetchone()[0]
        self.assertEqual(self.call("experience_resolve", {"uri": card["uri"]})["failure_boundary"], "")
        proc = subprocess.run(
            [sys.executable, "-m", "store.workspace_migrate", "upgrade", "--source", self.db],
            cwd=Path(__file__).resolve().parents[1],
            check=True,
            capture_output=True,
            text=True,
        )
        result = json.loads(proc.stdout)
        self.assertEqual(
            (result["previous_schema"], result["schema"], result["library_uuid"]), (4, 5, original)
        )
        self.assertFalse(workspace_migrate.upgrade(self.db)["changed"])
        self.assertEqual(self.call("experience_resolve", {"uri": card["uri"]})["revision"], card["revision"])
