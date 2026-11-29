"""Regression tests for legacy upgrades, indexed search, and live WAL snapshots."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from store import keyword_index, knowledge, library


class StorageIndexTest(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.db = str(Path(self.folder.name) / "library.sqlite3")

    def stage(self, sid, title, content):
        digest = hashlib.sha256(content.encode()).hexdigest()
        return library.put(self.db, sid, "paper", title, content, digest)

    def publish(self, sid, problem, method, summary):
        part = library.read_source(self.db, sid)
        library.checkpoint(self.db, sid, part["digest"], 0, part["end_offset"], part["receipt"], summary,
                           [{"problem": problem, "method": method, "claim": summary, "evidence": part["content"]}])
        library.finalize(self.db, sid, part["digest"])

    def test_graph_overview_covers_published_sources_outside_evidence_limit(self):
        for sid in ("a", "b", "c"):
            self.stage(sid, "Paper " + sid, "Original experiment " + sid)
            self.publish(sid, "Same research question", "Method " + sid, "Experiment summary")
        self.stage("pending", "Pending source", "Pending original")

        overview = library.graph(self.db, limit=1, overview=True)
        self.assertEqual((overview["source_count"], overview["total_sources"]), (3, 3))
        self.assertFalse(overview["truncated"])
        self.assertEqual({n["source_id"] for n in overview["nodes"] if n["type"] == "source"}, {"a", "b", "c"})
        self.assertTrue(all("evidence" not in node for node in overview["nodes"]))
        self.assertEqual(len([edge for edge in overview["edges"] if edge["support_count"] == 1]), 3)
        self.assertTrue(library.graph(self.db, limit=1)["truncated"])

    def test_version_zero_migration_backfills_published_and_raw_indexes(self):
        old = "🙂这是蒸馏方法。"
        digest = hashlib.sha256(old.encode()).hexdigest()
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute(library._SOURCES_SQL)
            conn.execute(library._ENTRIES_SQL)
            conn.execute("INSERT INTO sources VALUES('old','paper','Old',?,?,'ready','Old summary',1)",
                         (old, digest))
            conn.execute("INSERT INTO entries VALUES('old',0,'ＡＢＣ','蒸馏','','','','这是蒸馏方法。',1,NULL,'')")
        self.assertEqual(library.raw_search(self.db, "蒸馏")[0]["match_offset"], old.index("蒸馏"))
        self.assertEqual(library.compare(self.db, "abc", "蒸馏")["source_count"], 1)
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 0)
        self.stage("next", "New", "新候选。")
        with library._connection(self.db) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], library._SCHEMA_VERSION)
            plan = conn.execute("EXPLAIN QUERY PLAN SELECT source_id FROM entries WHERE problem_key='abc'")
            self.assertIn("entries_by_problem", " ".join(row[3] for row in plan))
        self.assertEqual(library.raw_search(self.db, "蒸馏")[0]["match_offset"], old.index("蒸馏"))
        self.assertEqual(library.compare(self.db, "abc", "蒸馏")["source_count"], 1)

    def test_indexed_results_equal_scan_through_aliases_revisions_and_rowid_reuse(self):
        self.stage("a", "Long Résult", '😀原文 域检索 "quad" FoObar.')
        self.publish("a", "Shared scope", "检索", "Pipeline.")
        self.stage("b", "Mixed Methods", "Second fragment 蒸馏.")
        self.publish("b", "异名", "蒸馏", "中文摘要")
        knowledge.add_alias(self.db, "problem", "异名", "Shared scope")
        def check(query):
            actual = library.search(self.db, query), library.raw_search(self.db, query)
            with patch.object(keyword_index, "available", return_value=False):
                expected = library.search(self.db, query), library.raw_search(self.db, query)
            self.assertEqual(actual, expected, query)

        for query in ("检索", "检", "域检索", "蒸馏", "长文本检索", '"quad"', "FoO", "foobar", "q",
                      "Shared scope", "中文摘要", "Résu", "pipeline", "Mixed", 'a"1', "\ue000检索"):
            check(query)
        self.assertEqual(len(library.search(self.db, "shared scope")["entries"]), 2)
        self.stage("a", "Fresh", "新的证据量化指标。")
        self.assertFalse(library.raw_search(self.db, "FoO"))
        self.assertTrue(library.search(self.db, "pipeline")["entries"][0]["pending_update"])
        check("量化")
        self.publish("a", "New scope", "量化", "新版摘要")
        self.assertFalse(library.search(self.db, "pipeline")["entries"])
        check("新版摘要")
        library.remove(self.db, "b")
        self.stage("c", "Reused", "完全不同的内容。")
        self.publish("c", "不同的条件", "", "新的记录")
        check("蒸馏")
        check("不同")

    def test_wal_live_reader_and_online_backup_include_committed_writes(self):
        self.stage("one", "Title", "first")
        with library._connection(self.db) as reader:
            self.assertEqual(reader.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(reader.execute("SELECT count(*) FROM sources").fetchone()[0], 1)
            self.stage("two", "Title", "second")
            self.assertEqual(reader.execute("SELECT count(*) FROM sources").fetchone()[0], 1)
            backup = str(Path(self.folder.name) / "backup.sqlite3")
            with closing(sqlite3.connect(self.db)) as live, closing(sqlite3.connect(backup)) as dest:
                live.backup(dest)
        self.assertEqual(library.status(backup)["counts"]["pending"], 2)
        self.assertEqual(library.raw_search(backup, "second")[0]["source_id"], "two")

    def test_racing_first_writers_create_one_schema(self):
        start = Barrier(4)
        def write(index):
            start.wait(timeout=10)
            self.stage(str(index), "Concurrent", f"first write {index}")
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(write, range(4)))
        self.assertEqual(library.status(self.db)["counts"]["pending"], 4)

    def test_comparison_filters_before_limiting_and_duplicate_checkpoint_is_idempotent(self):
        for sid, kind in (("a", "chat"), ("b", "paper"), ("c", "paper"), ("d", "paper")):
            body = "Source " + sid
            digest = hashlib.sha256(body.encode()).hexdigest()
            library.put(self.db, sid, kind, sid, body, digest)
            self.publish(sid, "Shared", "Method", "Finding")
        self.stage("b", "Updating", "A new pending revision.")
        source_c = library.get_source_metadata(self.db, "c")
        library.review(self.db, "c", source_c["digest"], 0, "insufficient", "Uncertain comparison")
        result = library.compare(self.db, "Shared", limit=1, papers_only=True)
        self.assertEqual([entry["source_id"] for entry in result["entries"]], ["d"])
        self.assertEqual(result["source_count"], 1)
        self.assertFalse(result["truncated"])

        part = library.read_source(self.db, "b")
        args = (self.db, "b", part["digest"], 0, part["end_offset"], part["receipt"])
        library.checkpoint(*args, "First", [], "First result", assessments=[])
        library.checkpoint(*args, "Second", [], "Late result", assessments=[])
        library.finalize(self.db, "b", part["digest"])
        self.assertEqual(library.checkpoint(*args, "Third", [], "Later still", assessments=[])["status"], "ready")
        self.assertEqual(library.page(self.db, "source", "b", include_entries=True)["summary"], "First")


if __name__ == "__main__":
    unittest.main()
