"""Isolated regression tests for versioned incremental paper discovery."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from store import embedding, library, semantic


class EncoderCacheTests(unittest.TestCase):
    def test_reuse_loaded_encoder_until_local_assets_change(self):
        with TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "model").mkdir()
            files = list(embedding._FILES)
            weights = home / "model" / Path(files[0]).name
            tokenizer = home / "model" / Path(files[1]).name
            weights.write_bytes(b"weights")
            tokenizer.write_bytes(b"tokenizer")
            with patch.object(embedding, "_Encoder", side_effect=lambda path: object()) as load:
                first = embedding._encoder_from(home)
                self.assertIs(embedding._encoder_from(home), first)
                self.assertEqual(load.call_count, 1)
                weights.write_bytes(b"reinstalled-weights")
                self.assertIsNot(embedding._encoder_from(home), first)
                self.assertEqual(load.call_count, 2)
                tokenizer.unlink()
                with self.assertRaises(embedding.EmbeddingUnavailable):
                    embedding._encoder_from(home)


class FixtureEncoder:
    dimension = 4
    model_id = "controlled-cross-language"

    def __init__(self):
        self.passages = []
        self.queries = []
        self.on_batch = None

    def encode_queries(self, texts):
        self.queries.extend(texts)
        return [self.vector(t) for t in texts]

    def encode_passages(self, texts):
        self.passages.extend(texts)
        if self.on_batch:
            self.on_batch()
        return [self.vector(t) for t in texts]

    @staticmethod
    def vector(text):
        groups = [("翻看过去", "prior trajectories"), ("星体", "stellar"), ("肥料", "fertilizer")]
        for index, terms in enumerate(groups):
            if any(term in text for term in terms):
                return [float(i == index) for i in range(4)]
        return [0, 0, 0, 1]


class SemanticDiscoveryTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix="wiki-paper-discovery-")
        self.addCleanup(directory.cleanup)
        self.db = str(Path(directory.name) / "test.sqlite")
        self.encoder = FixtureEncoder()
        self.question = "遇到错误时能翻看过去的经验吗？"

    def put(self, sid, text, *, kind="paper", title=None, ranges=None):
        digest = sha256(text.encode()).hexdigest()
        info = None if ranges is None else {"path_key": self.db + ".pdf", "stamp": digest}
        return library.put(self.db, sid, kind, title or ("Title " + sid), text, digest, info, ranges)

    def find(self, query=None, **kwargs):
        return semantic.discover(self.db, query or self.question, encoder=self.encoder, **kwargs)

    def test_discovery_is_paper_only_points_into_current_raw_paper_and_reuses_cache(self):
        q = "An agent referred to prior trajectories after a failed action."
        text = "[PDF 1]\nStellar measurements.\n\n[PDF 2]\n" + q
        start1, stop1, start2 = text.index("Stellar"), text.index(".")+1, text.index(q)
        self.put("A", text, ranges=[{"page": 1, "start": start1, "end": stop1},
                                     {"page": 2, "start": start2, "end": len(text)}])
        self.put("B", "A stellar study.")
        self.put("C", q, kind="chat")
        self.put("D", q, kind="note")
        result = self.find()
        self.assertEqual(result["coverage"]["total_papers"], 2)
        self.assertTrue(result["coverage"]["complete"])
        self.assertEqual([p["source_id"] for p in result["papers"]], ["A"])
        hit = result["papers"][0]
        self.assertEqual((hit["passage"], hit["evidence_start"], hit["evidence_page"]), (q, start2, 2))
        self.assertTrue(hit["evidence_page_verified"])
        self.assertEqual(hit["match"], ["semantic"])
        self.assertEqual(hit["status"], "pending")
        calls = list(self.encoder.passages)
        self.assertEqual(self.find()["indexed_this_call"], 0)
        self.assertEqual(self.encoder.passages, calls)
        self.assertEqual(len(self.encoder.queries), 2)
        self.put("E", "A stellar study.")
        self.find()
        # Same paragraph in different papers is encoded only once.
        self.assertEqual(self.encoder.passages.count("A stellar study."), 1)

    def test_pending_replacement_is_current_title_kind_and_version_fence(self):
        text = "This paper used prior trajectories."
        self.put("A", text)
        read = library.read_source(self.db, "A")
        library.checkpoint(self.db, "A", read["digest"], 0, read["end_offset"], read["receipt"], "Findings",
                           [{"claim": "prior trajectories", "evidence": text}])
        library.finalize(self.db, "A", read["digest"])
        self.assertEqual(self.find()["papers"][0]["status"], "ready")
        self.put("A", "New research on stellar formation.")
        self.assertEqual(self.find(build=False)["papers"], [])
        updated = self.find("星体")["papers"][0]
        self.assertTrue(updated["pending_update"])
        self.assertEqual(updated["digest"], sha256(b"New research on stellar formation.").hexdigest())
        self.put("A", "New research on stellar formation.", title="prior trajectories")
        self.assertEqual(self.find(build=False)["papers"], [])
        renamed = self.find()["papers"][0]
        self.assertIsNone(renamed["evidence_start"])
        self.assertEqual(renamed["passage"], "prior trajectories")
        self.assertEqual(self.encoder.passages.count("New research on stellar formation."), 1)
        self.put("A", "New research on stellar formation.", kind="chat")
        self.assertEqual(self.find()["papers"], [])
        library.remove(self.db, "A")
        with library._connection(self.db) as conn:
            for table in ("discovery_vectors", "discovery_spans", "discovery_papers"):
                self.assertEqual(conn.execute("SELECT count(*) FROM " + table).fetchone()[0], 0)
        self.put("A", text)
        self.assertEqual(self.find()["papers"][0]["passage"], text)

    def test_partial_index_model_change_and_read_only_calls(self):
        self.put("A", "decoys. " * 210 + "Agents used prior trajectories.")
        first = self.find(batch_size=1)
        self.assertFalse(first["coverage"]["complete"])
        calls = len(self.encoder.passages)
        self.assertEqual(self.find(build=False)["indexed_this_call"], 0)
        self.assertEqual(len(self.encoder.passages), calls)
        for _ in range(15):
            result = self.find(batch_size=1)
            self.assertLessEqual(result["indexed_this_call"], 1)
            if result["coverage"]["complete"]:
                break
        self.assertTrue(result["coverage"]["complete"])
        self.assertTrue(result["papers"])
        other = FixtureEncoder()
        other.model_id = "other-model-revision"
        self.assertEqual(semantic.discover(self.db, self.question, encoder=other, build=False)["papers"], [])
        self.assertTrue(semantic.discover(self.db, self.question, encoder=other)["papers"])
        self.assertTrue(other.passages)

    def test_overlapping_chunks_find_a_boundary_phrase_and_stay_on_the_pdf_page(self):
        first = "x" * 894 + "prior trajectories" + "x" * 80
        second = "z" * 200
        text = first + "\n[PDF 2]\n" + second
        self.put("A", text, ranges=[{"page": 1, "start": 0, "end": len(first)},
                                    {"page": 2, "start": text.index(second), "end": len(text)}])
        for _ in range(6):
            result = self.find(batch_size=1)
            if result["coverage"]["complete"]:
                break
        self.assertTrue(result["coverage"]["complete"])
        hit, = result["papers"]
        self.assertEqual(hit["evidence_page"], 1)
        self.assertIn("prior trajectories", hit["passage"])
        with library._connection(self.db) as conn:
            spans = [tuple(r) for r in conn.execute("SELECT start,stop FROM discovery_spans WHERE start>=0 ORDER BY start")]
        self.assertEqual(spans, [(0, 899), (780, len(first)), (text.index(second), len(text))])

    def test_readable_v1_index_is_retired_per_paper_without_reencoding_identical_passages(self):
        self.put("A", "This paper used prior trajectories.")
        self.find()
        new, old = semantic._key(self.encoder), semantic._key(self.encoder, version=1)
        # v1 tables and vectors have the same schema and encoder, but older span boundaries.
        with library._connection(self.db, write=True) as conn:
            conn.execute("PRAGMA defer_foreign_keys=ON")
            for table in ("discovery_spans", "discovery_papers", "discovery_vectors"):
                conn.execute(f"UPDATE {table} SET model=? WHERE model=?", (old, new))
        self.encoder.passages.clear()
        self.assertEqual(self.find(build=False)["papers"][0]["source_id"], "A")
        self.assertFalse(self.find(batch_size=1)["coverage"]["complete"])
        self.assertEqual(self.find(build=False)["papers"][0]["source_id"], "A")
        self.assertTrue(self.find(batch_size=1)["coverage"]["complete"])
        self.assertEqual(self.encoder.passages, [])
        with library._connection(self.db) as conn:
            for table in ("discovery_spans", "discovery_papers", "discovery_vectors"):
                self.assertEqual(conn.execute(f"SELECT count(*) FROM {table} WHERE model=?", (old,)).fetchone()[0], 0)

    def test_overlap_cannot_restore_removed_or_changed_source_during_encoding(self):
        self.put("A", "An agent used prior trajectories.")
        self.encoder.on_batch = lambda: self.put("A", "New stellar matter.")
        report = self.find()
        self.assertFalse(report["coverage"]["complete"])
        self.assertFalse(report["papers"])
        self.encoder.on_batch = lambda: library.remove(self.db, "A")
        self.assertEqual(self.find("星体")["coverage"]["total_papers"], 0)

    def test_concurrent_init_and_index(self):
        self.put("A", "An agent used prior trajectories.")
        barrier = Barrier(2)
        def search(_):
            encoder = FixtureEncoder()
            encoder.on_batch = lambda: barrier.wait(timeout=5)
            return semantic.discover(self.db, self.question, encoder=encoder)
        with ThreadPoolExecutor(max_workers=2) as threads:
            reports = list(threads.map(search, range(2)))
        self.assertTrue(all(r["papers"][0]["source_id"] == "A" for r in reports))
        self.assertEqual(sorted(r["indexed_this_call"] for r in reports), [0, 2])

    def test_shared_content_survives_deletion_and_pending_model_failure_falls_back(self):
        self.put("A", "A paper used prior trajectories.", title="Precise name")
        self.put("B", "A paper used prior trajectories.")
        self.put("chat", "A paper used prior trajectories.", kind="chat")
        self.find()
        library.remove(self.db, "A")
        self.assertEqual(self.find()["papers"][0]["source_id"], "B")
        with patch.object(embedding, "get_encoder", side_effect=embedding.EmbeddingUnavailable("missing local model")):
            fallback = semantic.discover(self.db, "prior trajectories")
        self.assertFalse(fallback["semantic_available"])
        self.assertEqual(fallback["detail"], "missing local model")
        item, = fallback["papers"]
        self.assertEqual(item["source_id"], "B")
        self.assertEqual(item["match"], ["keyword"])
        self.assertIsNone(item["similarity"])

    def test_keyword_collisions_do_not_outvote_a_cross_language_paraphrase(self):
        self.put("A", "This paper examines prior trajectories after failure.")
        self.put("decoy", "Only the kernel was tuned.", title="有没有办法提高预测准确率？")
        self.encoder.vector = lambda t: [1, 0, 0, 0] if ("prior" in t or "机器人" in t) else [.65, .76, 0, 0]
        report = self.find("有没有办法让机器人调整动作？")
        self.assertEqual(report["papers"][0]["source_id"], "A")

    def test_literal_in_current_raw_paper_stays_findable_after_full_indexing(self):
        self.put("A", "We tested SparseID-72 on simulated handovers.")
        self.put("B", "We tested unrelated algorithms.")
        result = self.find("SparseID-72")
        self.assertTrue(result["coverage"]["complete"])
        hit = result["papers"][0]
        self.assertEqual(hit["source_id"], "A")
        self.assertIn("keyword", hit["match"])
        self.assertIn("SparseID-72", hit["passage"])
        library.remove(self.db, "A")
        self.assertFalse(any("keyword" in p["match"] for p in self.find("SparseID-72")["papers"]))

    def test_vacuum_preserves_literal_passage_ownership_after_removals(self):
        self.put("A", "An early unneeded paragraph.")
        self.put("B", "Experiment Z9-Synthetic was carried out here.")
        self.put("C", "A later distractor.")
        self.find()
        library.remove(self.db, "A")
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("VACUUM")
        report = self.find("Z9-Synthetic", build=False)
        matched = [p for p in report["papers"] if "keyword" in p["match"]]
        self.assertEqual([p["source_id"] for p in matched], ["B"])
        self.assertIn("Z9-Synthetic", matched[0]["passage"])

    def test_empty_no_model_or_database_creation(self):
        with patch.object(embedding, "get_encoder", side_effect=AssertionError("must not load")):
            self.assertEqual(semantic.discover(self.db, "test")["coverage"]["total_papers"], 0)
        self.assertFalse(Path(self.db).exists())


if __name__ == "__main__":
    unittest.main()
