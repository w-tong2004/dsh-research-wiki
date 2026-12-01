import hashlib
import json
from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path

from store import ccfa_builtin, experience, knowledge, library, workspace, workspace_migrate as migration


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = str(self.root / "library.sqlite3")

    def add(self, text, sid="p", kind="paper", condition="same budget", title=None):
        library.put(self.db, sid, kind, title or sid, text, digest(text))
        part = library.read_source(self.db, sid)
        entries = [{"problem": "Q", "method": "A", "condition": condition, "claim": "A", "evidence": text}]
        library.checkpoint(self.db, sid, digest(text), 0, len(text), part["receipt"], "A", entries)
        library.finalize(self.db, sid, digest(text))
        return digest(text)

    def test_scoped_comparison_and_pinned_after_new_publication(self):
        old = self.add("A works with one trial.", title="Pilot study")
        self.add("Unrelated record.", sid="other")
        project = ccfa_builtin.dispatch(self.db, "ccfa_project", {"project_id": "demo", "title": "P"})
        ref = {"project_id": "demo", "revision": project["revision"], "source_id": "p", "digest": old}
        linked = workspace.dispatch(self.db, "project_link", ref)
        with self.assertRaisesRegex(ValueError, "changed"):
            workspace.dispatch(self.db, "project_link", {**ref, "remove": True})
        self.add("A changed with new data.", title="Follow-up study")
        args = {"project_id": "demo"}
        comp = workspace.dispatch(self.db, "project_compare", args)
        self.assertEqual(comp["total"], 1)
        self.assertEqual(workspace.dispatch(self.db, "project_materials", args)["items"][0]["title"], "Pilot study")
        self.assertEqual(comp["rows"][0]["title"], "Pilot study")
        self.assertEqual(comp["rows"][0]["evidence"]["quote"], "A works with one trial.")
        self.assertEqual(comp["rows"][0]["evidence"]["digest"], old)
        for fmt in ("markdown", "csv"):
            data = workspace.dispatch(self.db, "project_export", {**args, "format": fmt})["content"]
            self.assertIn(old, data)
            self.assertIn("Pilot study", data)
            self.assertNotIn("Follow-up study", data)
            self.assertIn("A works with one trial.", data)
            self.assertNotIn("Unrelated", data)
        with self.assertRaisesRegex(ValueError, "outside"):
            workspace.dispatch(self.db, "project_compare", {**args, "source_ids": ["other"]})
        self.assertTrue(
            workspace.dispatch(
                self.db, "project_link", {**ref, "revision": linked["revision"], "remove": True}
            )["items"]
            == []
        )

    def test_selected_dimensions_missing_different_and_both_exports(self):
        d1 = self.add("A on X.", condition="任务：分类；数据集：D；预算：100；指标：F1")
        d2 = self.add("B on Y.", sid="b", condition="task: classification; dataset: D; budget: 200")
        project = ccfa_builtin.dispatch(self.db, "ccfa_project", {"project_id": "p", "title": "Comparison"})
        for sid, version in (("p", d1), ("b", d2)):
            project = workspace.dispatch(
                self.db,
                "project_link",
                {"project_id": "p", "source_id": sid, "digest": version, "revision": project["revision"]},
            )
        a = {"project_id": "p", "dimensions": ["budget", "metric", "dataset"]}
        compared = workspace.dispatch(self.db, "project_compare", a)
        self.assertEqual(compared["condition_checks"]["budget"]["status"], "different")
        self.assertEqual(compared["condition_checks"]["metric"]["status"], "incomplete")
        self.assertEqual(compared["condition_checks"]["dataset"]["status"], "reported")
        self.assertEqual(compared["rows"][0]["condition_status"]["metric"], "missing")
        self.assertNotIn("task", compared["rows"][0]["condition_status"])
        for fmt in ("csv", "markdown"):
            out = workspace.dispatch(self.db, "project_export", {**a, "format": fmt})["content"]
            for text in ("条件不同", "未报告", "100", "200", "F1"):
                self.assertIn(text, out)

    def test_discussion_original_citations_archival_roundtrip_and_stale_edits(self):
        content = "Before. The paper reported 37 trials. After."
        rev = self.add(content)
        quote = "The paper reported 37 trials."
        start = content.index(quote)
        anchor = {"start": start, "end": start + len(quote), "quote": quote}
        new = library.discussion_save(self.db, "p", rev, "My comment", evidence_refs=[anchor])
        note = library.read_source(self.db, new["source_id"])
        self.assertEqual(note["content"], "My comment")
        self.assertEqual(note["discussion_origin"]["evidence"][0]["quote"], quote)
        with self.assertRaisesRegex(ValueError, "note_revision"):
            library.discussion_save(
                self.db, "p", rev, "My comment", new["source_id"], new["digest"], [], expected_revision="old"
            )
        with self.assertRaisesRegex(ValueError, "does not match"):
            library.discussion_save(
                self.db, "p", rev, "Wrong quote", evidence_refs=[{**anchor, "quote": "My comment"}]
            )
        self.add("Revised paper.")
        origin = library.read_source(self.db, new["source_id"])["discussion_origin"]
        self.assertTrue(origin["paper_changed"])
        r = origin["evidence"][0]
        read = library.read_source(self.db, r["source_id"], r["start"], r["end"] - r["start"], r["digest"])
        self.assertEqual((read["content"], read["evidence_receipt"]), (quote, r["receipt"]))

    def test_archives_preserve_manual_records_exemplars_and_project_state(self):
        text = "Abstract\nOur study presents A.\nMethod\nWe used A."
        self.add(text)
        ccfa_builtin.dispatch(self.db, "ccfa_exemplar", {"source_id": "p", "venue": "TestConf"})
        knowledge.add_alias(self.db, "method", "Alias", "Method A")
        ccfa_builtin.dispatch(
            self.db,
            "ccfa_sync",
            {
                "project_id": "s",
                "ccfa_yaml": {"title": "Study"},
                "task_state": {"task_id": "s", "phase": "review"},
            },
        )
        for kind, detail in (("exemplars", "TestConf"), ("aliases", "Method A"), ("project_state", "review")):
            args = {"kind": kind, "project_id": "s"}
            result = workspace.dispatch(self.db, "archive_list", args)
            self.assertGreater(result["total"], 0)
            if kind == "exemplars":
                self.assertTrue(result["items"][0]["evidence"]["available"])
            for fmt in ("csv", "markdown"):
                out = workspace.dispatch(self.db, "archive_export", {**args, "format": fmt})["content"]
                self.assertIn(detail, out)

    def test_admission_rechecks_full_trace_and_rejects_clipped_success(self):
        log = "tests passed\nTASK ACCEPTANCE: PASS\nerror: final grading failed"
        for kind in ("note", "chat"):
            with self.assertRaisesRegex(ValueError, "whole-task"):
                library.put(self.db, kind, kind, kind, log, digest(log))
            research = "A progress note about a run.\ntests passed\nThe whole task was unresolved."
            library.put(self.db, kind, kind, kind, research, digest(research))
            with self.assertRaisesRegex(ValueError, "whole-task"):
                experience.dispatch(
                    self.db,
                    "experience_distill",
                    {
                        "source_id": kind,
                        "digest": digest(research),
                        "start": 0,
                        "end": research.index("\nThe"),
                    },
                )
        for raw in ("tests passed", "TASK ACCEPTANCE: PASS", log):
            with self.assertRaisesRegex(ValueError, "whole-task"):
                library.put(self.db, "x", "trajectory", "x", raw, digest(raw))
        self.assertEqual(experience.dispatch(self.db, "experience_list", {})["total"], 0)

    def test_native_benchmark_verdict_and_grounded_human_acceptance(self):
        cases = [
            {"instance_id": "app-18", "resolved": True},
            {
                "type": "benchmark_result",
                "task_id": "train-01",
                "score": 0.91,
                "pass_threshold": 0.90,
                "report_path": "outputs/eval.json",
            },
            {
                "type": "human_review",
                "task_id": "sync-notes",
                "status": "accepted",
                "evidence": "验收记录 #12",
            },
            [
                {"role": "tool", "content": "4 passed"},
                {"role": "user", "content": "I verified that all acceptance criteria were met."},
            ],
        ]
        for i, case in enumerate(cases):
            text = json.dumps(case, ensure_ascii=False)
            ident = f"native-{i}"
            library.put(self.db, ident, "trajectory", ident, text, digest(text))
            card = experience.dispatch(
                self.db, "experience_distill", {"source_id": ident, "digest": digest(text)}
            )
            self.assertEqual(card["kind"], "skill")
        for item in [
            {"instance_id": "api-47", "resolved": False},
            {"role": "assistant", "instance_id": "api-47", "resolved": True},
            {
                "type": "benchmark_result",
                "task_id": "x",
                "scope": "unit_test",
                "score": 1.0,
                "max_score": 1,
                "report": "test.xml",
            },
            {"type": "benchmark_result", "task_id": "x", "score": 0.99, "report": "test.xml"},
        ]:
            text = json.dumps(item)
            with self.assertRaisesRegex(ValueError, "whole-task"):
                library.put(self.db, "bad", "trajectory", "bad", text, digest(text))

    def legacy(self):
        self.add("Original quote.")
        # Simulate the exact former user_version=2 by stripping the extension from this test fixture.
        with closing(sqlite3.connect(self.db)) as conn, conn:
            for typ in ("trigger", "index", "table"):
                names = list(
                    conn.execute(
                        "SELECT name FROM sqlite_schema WHERE type=? AND name LIKE 'workspace_%'", (typ,)
                    )
                )
                for (name,) in names:
                    conn.execute(f'DROP {typ} "{name}"')
            conn.execute("PRAGMA user_version=2")

    def test_migrate_verify_barrier_rollback_postcutover_and_corruption(self):
        self.legacy()
        new, backup, old = (self.root / f"{s}.db" for s in ("new", "backup", "restore"))
        report = migration.migrate(self.db, new, backup)
        self.assertEqual(report["tables"]["entries"]["original"], 1)
        self.assertEqual(migration.verify(backup, new)["anchors"]["entry_quotes"], "verified")
        migration.seal(self.db, backup)
        with (
            closing(sqlite3.connect(self.db)) as conn,
            conn,
            self.assertRaisesRegex(sqlite3.IntegrityError, "sealed"),
        ):
            conn.execute("UPDATE sources SET title='lost'")
        self.db = str(new)
        self.add("Added after promotion.", sid="late")
        ccfa_builtin.dispatch(self.db, "ccfa_project", {"project_id": "new", "title": "After cutover"})
        project = ccfa_builtin.dispatch(self.db, "ccfa_project", {"project_id": "new"})
        workspace.dispatch(
            self.db,
            "project_link",
            {
                "project_id": "new",
                "source_id": "late",
                "digest": digest("Added after promotion."),
                "revision": project["revision"],
            },
        )
        migration.rollback(self.db, old)
        with closing(sqlite3.connect(old)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 2)
            self.assertEqual(
                conn.execute("SELECT title FROM ccfa_projects WHERE project_id='new'").fetchone()[0],
                "After cutover",
            )
            self.assertEqual(
                conn.execute("SELECT source_id FROM workspace_project_sources").fetchone()[0], "late"
            )
            self.assertEqual(
                conn.execute("SELECT content FROM sources WHERE source_id='late'").fetchone()[0],
                "Added after promotion.",
            )
        with self.assertRaisesRegex(ValueError, "Reconciliation"):
            migration.verify(backup, new)

    def test_rejected_legacy_source_is_only_in_snapshot_and_seal_detects_drift(self):
        self.legacy()
        text = "0 passed, 2 failed"
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute(
                """INSERT INTO sources(source_id,kind,title,content,digest,status,updated_at)
                VALUES('bad','trajectory','bad',?,?,'pending',2)""",
                (text, digest(text)),
            )
        new, backup, restored = (self.root / f"{s}.db" for s in ("new", "backup", "restored"))
        report = migration.migrate(self.db, new, backup)
        self.assertEqual(report["tables"]["sources"]["retained_in_backup"], 1)
        self.assertIsNone(library.get_source_metadata(str(new), "bad"))
        migration.rollback(new, restored)
        with closing(sqlite3.connect(restored)) as conn:
            self.assertEqual(
                conn.execute("SELECT content FROM sources WHERE source_id='bad'").fetchone()[0], text
            )
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE sources SET title='new' WHERE source_id='p'")
        with self.assertRaisesRegex(ValueError, "changed"):
            migration.seal(self.db, backup)

    def test_reviewed_legacy_skill_and_replication_round_trip(self):
        good = json.dumps({"instance_id": "case-8", "resolved": True})
        bad = "tests passed"
        library.put(self.db, "good", "trajectory", "Bench", good, digest(good))
        library.put(self.db, "partial", "note", "Partial run", bad, digest(bad))
        ref = experience.dispatch(
            self.db, "experience_distill", {"source_id": "good", "digest": digest(good)}
        )
        self.legacy()
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.row_factory = sqlite3.Row
            row = dict(conn.execute("SELECT * FROM agent_experiences").fetchone())
            row.update(
                exp_id="a" * 24,
                source_id="partial",
                digest=digest(bad),
                evidence_start=0,
                evidence_end=len(bad),
                evidence_quote=bad,
            )
            conn.execute(
                f"INSERT INTO agent_experiences({','.join(row)}) VALUES({','.join('?' for _ in row)})",
                tuple(row.values()),
            )
        new, backup, old = (self.root / f"{s}.db" for s in ("new", "backup", "old"))
        migration.migrate(self.db, new, backup)
        cards = experience.dispatch(str(new), "experience_list", {})
        self.assertEqual([r["exp_id"] for r in cards["items"]], [ref["exp_id"]])
        migration.rollback(new, old)
        with closing(sqlite3.connect(old)) as conn:
            self.assertEqual(
                conn.execute("SELECT count(*) FROM agent_experiences WHERE status='active'").fetchone()[0], 2
            )
            token = conn.execute("SELECT value FROM workspace_meta WHERE key='library_uuid'").fetchone()[0]
        again = self.root / "upgraded.db"
        migration.migrate(old, again, self.root / "next-backup.db")
        self.assertEqual(experience.dispatch(str(again), "experience_list", {})["total"], 1)
        with closing(sqlite3.connect(again)) as conn:
            self.assertEqual(
                conn.execute("SELECT value FROM workspace_meta WHERE key='library_uuid'").fetchone()[0], token
            )


if __name__ == "__main__":
    unittest.main()
