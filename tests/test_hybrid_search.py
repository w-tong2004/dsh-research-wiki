"""End-to-end tests for multilevel hybrid retrieval, independent of network access."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from store import (
    cancellation,
    embedding,
    experience,
    hybrid_index,
    library,
    retrieval,
    semantic,
    vector_search,
)


class Encoder:
    dimension = 3
    model_id = "test-bge-space"

    def encode_hybrid(self, texts):
        dense, sparse = [], []
        for text in texts:
            topic = 1 if "orbits" in text or "轨道" in text else 2
            dense.append([0.1, float(topic == 1), float(topic == 2)])
            sparse.append({topic: 2.0})
        return dense, sparse


class Reranker:
    model_id = "test-cross-encoder"

    def score(self, query, passages):
        return [float("periodic" in text) for text in passages]


class HybridIndexTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = str(Path(folder.name) / "isolated.sqlite3")
        self.encoder = Encoder()

    def put(self, sid, body, kind="paper"):
        digest = sha256(body.encode()).hexdigest()
        library.put(self.db, sid, kind, sid, body, digest)
        return digest

    def build(self, size=2):
        for _ in range(64):
            report = semantic.build_hybrid_index(self.db, size, self.encoder)
            self.assertLessEqual(report["indexed_this_call"], size)
            if report["complete"]:
                return report
        self.fail("Index did not converge")

    @unittest.skipUnless(find_spec("numpy"), "memmap fallback requires NumPy")
    def test_channels_rerank_and_source_revision_fences(self):
        text = "The observed orbits are periodic."
        digest = self.put("planet", text)
        read = library.read_source(self.db, "planet")
        library.checkpoint(
            self.db,
            "planet",
            digest,
            0,
            read["end_offset"],
            read["receipt"],
            "orbits",
            [{"claim": "periodic orbits", "evidence": text}],
        )
        library.finalize(self.db, "planet", digest)
        self.put("notes", "A financial diary.", kind="note")
        self.assertEqual(self.build()["indexed_sources"], 2)
        # The memmap backend can be exercised without installing native SQLite extensions.
        with patch.object(vector_search, "_load", return_value=False):
            result = semantic.search(
                self.db, "轨道", encoder=self.encoder, rerank=Reranker()
            )
            self.assertEqual(result["backend"], "numpy.memmap")
            self.assertTrue(
                {"dense_card", "dense_span", "learned_sparse", "graph"}
                <= set(result["channels"])
            )
            hit = result["hits"][0]
            self.assertEqual(hit["source_id"], "planet")
            self.assertEqual(hit["evidence_quote"], text)
            self.assertEqual(hit["rerank_logit"], 1)
            self.assertEqual(hit["digest"], digest)
            # A rewritten source instantly drops the old index, even without a rebuild.
            self.put("planet", "Completely new material.")
            r = semantic.search(
                self.db, "轨道", encoder=self.encoder, graph_rank={}, rerank=False
            )
            self.assertFalse(any(h["digest"] == digest for h in r["hits"]))
            self.assertFalse(r["coverage"]["complete"])
        self.build()
        library.remove(self.db, "notes")
        with library._connection(self.db) as conn:
            self.assertFalse(
                conn.execute(
                    "SELECT 1 FROM bge_chunks WHERE source_id='notes'"
                ).fetchone()
            )
            self.assertFalse(conn.execute("PRAGMA foreign_key_check").fetchall())

    @unittest.skipUnless(find_spec("numpy"), "memmap fallback requires NumPy")
    def test_concurrent_memmap_isolation_and_invalidation(self):
        self.put("first", "periodic orbits")
        self.build()

        def query(_):
            return semantic.search(
                self.db, "轨道", encoder=self.encoder, graph_rank={}, rerank=False
            )

        with patch.object(vector_search, "_load", return_value=False):
            with ThreadPoolExecutor(max_workers=4) as workers:
                reports = list(workers.map(query, range(8)))
            self.assertTrue(all(r["hits"][0]["source_id"] == "first" for r in reports))
            self.put("second", "orbits archived")
            self.build()
            library.remove(self.db, "first")
            report = query(None)
            self.assertTrue(report["hits"])
            self.assertTrue(all(h["source_id"] == "second" for h in report["hits"]))

    def test_fallback_readonly_and_model_fence(self):
        self.put("pending", "ExactCase new term.")
        with patch.object(
            embedding,
            "get_encoder",
            side_effect=embedding.EmbeddingUnavailable("offline"),
        ):
            report = semantic.search(self.db, "ExactCase", graph_rank={})
            unavailable = semantic.build_hybrid_index(self.db)
            self.assertFalse(unavailable["available"])
            self.assertEqual(unavailable["total_sources"], 1)
            self.assertEqual(unavailable["indexed_this_call"], 0)
        self.assertEqual(report["detail"], "offline")
        self.assertFalse(report["semantic_available"])
        self.assertEqual(report["hits"][0]["source_id"], "pending")
        with library._connection(self.db) as conn:
            self.assertFalse(library._has_table(conn, "bge_chunks"))
        self.build()
        other = Encoder()
        other.model_id = "different-vector-space"
        r = semantic.search(
            self.db, "ExactCase", encoder=other, graph_rank={}, rerank=False
        )
        self.assertFalse(r["semantic_available"])
        self.assertEqual(r["hits"][0]["match"], ["keyword"])

    def test_overlapping_indexers_cannot_commit_an_old_embedding(self):
        self.put("changed", "This version has orbits.")
        original = self.encoder.encode_hybrid

        def edit_during_inference(texts):
            vectors = original(texts)
            self.put("changed", "This is a new version.")
            return vectors

        with patch.object(
            self.encoder, "encode_hybrid", side_effect=edit_during_inference
        ):
            report = hybrid_index.build(self.db, 16, self.encoder)
        self.assertEqual(report["indexed_this_call"], 0)
        self.assertFalse(report["complete"])
        self.assertTrue(self.build()["complete"])

    def test_resume_legacy_cursor_inside_leading_whitespace(self):
        body = " " * 1550 + "x" * 400
        self.put("padded", body)
        hybrid_index.build(self.db, 2, self.encoder)
        with library._connection(self.db, write=True) as c:
            anchor = c.execute(
                "SELECT start_offset FROM bge_chunks WHERE level=2"
            ).fetchone()[0]
            self.assertEqual(anchor, 1550)
            # Old indexers saved 1440, inside the whitespace before their last anchor.
            c.execute(
                "UPDATE bge_state SET cursor=1440 WHERE source_id='padded' AND stage=2"
            )
        self.assertTrue(self.build(1)["complete"])
        with library._connection(self.db) as c:
            spans = list(
                c.execute(
                    "SELECT start_offset,end_offset,passage FROM bge_chunks WHERE level=2 ORDER BY start_offset"
                )
            )
        covered = 1550
        for start, stop, quote in spans:
            self.assertLessEqual(start, covered)
            self.assertEqual(body[start:stop], quote)
            covered = max(covered, stop)
        self.assertEqual(covered, len(body))

    def test_public_build_entry_point_indexes_a_notes_only_library(self):
        self.put("notes", "A local note.", kind="note")
        report = semantic.build_index(self.db, encoder=self.encoder)
        self.assertTrue(report["complete"])
        self.assertEqual(report["indexed_sources"], 1)
        self.assertGreater(report["indexed_passages"], 0)

    def test_cancelled_batch_rolls_back_and_resumes_from_last_committed_cursor(self):
        self.put("p", "orbits " * 800)
        first = hybrid_index.build(self.db, 1, self.encoder)
        self.assertEqual(first["indexed_passages"], 1)
        event = Event()
        encode = self.encoder.encode_hybrid

        def stop_after_embedding(texts):
            result = encode(texts)
            event.set()
            return result

        try:
            cancellation.bind(event.is_set)
            with patch.object(
                self.encoder, "encode_hybrid", side_effect=stop_after_embedding
            ):
                with self.assertRaises((InterruptedError, sqlite3.OperationalError)):
                    hybrid_index.build(self.db, 2, self.encoder)
        finally:
            cancellation.bind(None)
        with library._connection(self.db) as conn:
            self.assertEqual(
                conn.execute("SELECT count(*) FROM bge_chunks").fetchone()[0], 1
            )
            self.assertEqual(
                tuple(conn.execute("SELECT stage,cursor FROM bge_state").fetchone()),
                (1, 0),
            )
        self.assertTrue(self.build(1)["complete"])

    def test_graph_card_fusion_and_reanchoring_after_an_existing_build(self):
        body = "Observed trace. All tests passed."
        digest = self.put("traceA", body, kind="chat")
        self.put("traceB", body, kind="chat")
        with library._connection(self.db, write=True) as conn:
            experience.ensure_schema(conn)
            conn.execute(
                """INSERT INTO agent_experiences(exp_id,exp_kind,title,trigger_or_error,body_json,
                source_id,digest,evidence_start,evidence_end,evidence_quote,created_at,updated_at)
                VALUES('test-card','skill','quasarrescue','trigger','{}','traceA',?,0,?,?,1,1)""",
                (digest, len(body), body),
            )

        def lookup():
            report = semantic.search(
                self.db, "quasarrescue", encoder=self.encoder, rerank=False
            )
            return [
                (h["source_id"], h["evidence_quote"], h["match"])
                for h in report["hits"]
                if h["target_kind"] == "experience"
            ]

        self.assertEqual(lookup(), [("traceA", body, ["graph"])])
        if not find_spec("numpy"):
            return
        self.build()
        self.assertIn("dense_card", lookup()[0][2])
        with library._connection(self.db, write=True) as conn:
            # Simulate the previous build's trigger set, then move the card via the same
            # columns used by distillation when identical experience gains new support.
            conn.execute("DROP TRIGGER bge_move_agent_experiences")
            conn.execute(
                "UPDATE agent_experiences SET source_id='traceB',digest=? WHERE exp_id='test-card'",
                (digest,),
            )
            self.assertTrue(
                conn.execute(
                    "SELECT 1 FROM bge_chunks WHERE source_id='traceA' AND target_kind='experience'"
                ).fetchone()
            )
        self.assertEqual(lookup(), [("traceB", body, ["graph"])])
        self.build()
        with library._connection(self.db) as conn:
            found = conn.execute(
                "SELECT source_id FROM bge_chunks WHERE target_kind='experience'"
            ).fetchall()
            self.assertEqual([r[0] for r in found], ["traceB"])
        with library._connection(self.db, write=True) as conn:
            conn.execute(
                "UPDATE agent_experiences SET source_id='traceA',digest=? WHERE exp_id='test-card'",
                (digest,),
            )
            self.assertFalse(
                conn.execute(
                    "SELECT 1 FROM bge_state WHERE source_id IN ('traceA','traceB')"
                ).fetchone()
            )

    def test_weight_validation_and_override(self):
        defaults = retrieval.weights()
        self.assertEqual(defaults["dense_card"], 1.0)
        self.assertEqual(defaults["keyword"], 0.8)
        overridden = retrieval.weights({"keyword": 4.0, "document": 0.0})
        self.assertEqual(overridden["keyword"], 4.0)
        self.assertEqual(overridden["document"], 0.0)
        self.assertEqual(overridden["dense_card"], 1.0)
        with self.assertRaises(ValueError):
            retrieval.weights({"bogus": 1.0})
        with self.assertRaises(ValueError):
            retrieval.weights({"keyword": -0.1})
        with self.assertRaises(ValueError):
            retrieval.weights({"keyword": True})
        with self.assertRaises(ValueError):
            retrieval.weights({"keyword": float("nan")})
        with self.assertRaises(ValueError):
            retrieval.weights({"keyword": float("inf")})
        with self.assertRaises(ValueError):
            retrieval.weights({"keyword": float("-inf")})
        with self.assertRaises(ValueError):
            retrieval.weights(["keyword"])

    def test_weight_override_flows_through_semantic_search(self):
        self.put("pending", "ExactCase new term.")
        with patch.object(
            embedding,
            "get_encoder",
            side_effect=embedding.EmbeddingUnavailable("offline"),
        ):
            report = semantic.search(
                self.db, "ExactCase", graph_rank={}, weights={"keyword": 5.0}
            )
        self.assertEqual(report["hits"][0]["match"], ["keyword"])
        self.assertAlmostEqual(report["hits"][0]["rrf_score"], 5.0 / 61)
        with self.assertRaises(ValueError):
            semantic.search(self.db, "ExactCase", graph_rank={}, weights={"bogus": 1.0})


if __name__ == "__main__":
    unittest.main()
