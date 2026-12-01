"""Encoder caching, historical evidence and the read-only paper-discovery adapter."""
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from store import embedding, library, search_index, search_v1, semantic
from tests.test_hybrid_search import Encoder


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


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = str(Path(tmp.name) / "test.sqlite")
        self.encoder = Encoder()

    def put(self, text, *, sid="paper", kind="paper", ranges=None, expected=None):
        digest = sha256(text.encode()).hexdigest()
        registration = {"path_key": self.db + ".pdf", "stamp": digest} if ranges else None
        library.put(self.db, sid, kind, "Title "+sid, text, digest, file_info=registration,
                    page_ranges=ranges, expected_digest=expected)
        return digest

    def publish(self, text, summary="Summary"):
        read = library.read_source(self.db, "paper")
        library.checkpoint(self.db, "paper", read["digest"], 0, read["end_offset"], read["receipt"], summary,
                           [{"claim": text, "evidence": text}])
        library.finalize(self.db, "paper", read["digest"])

    def build(self):
        while not semantic.build_index(self.db, encoder=self.encoder)["complete"]:
            pass

    def test_discover_is_paper_only_one_hit_per_source_and_read_only(self):
        self.put("Observations of a quasar")
        self.put("A quasar discussed in a note", kind="note", sid="note")
        self.put("A second quasar observed", sid="other")
        self.build()
        calls = self.encoder.calls.copy()
        result = semantic.discover(self.db, "天体", encoder=self.encoder, build=True)
        self.assertEqual({p["source_id"] for p in result["papers"]}, {"paper","other"})
        self.assertEqual(len(result["papers"]), 2)
        self.assertEqual(result["indexed_this_call"], 0)
        self.assertEqual(self.encoder.calls, calls)

    def test_staged_revision_uses_published_evidence_without_assigning_old_quote_to_new_digest(self):
        previous = "Published sodium result."
        digest = self.put(previous)
        self.publish(previous)
        self.build()
        new = self.put("Revised quasar result.", expected=digest)
        result = search_v1.search(self.db, "sodium", mode="exact")
        self.assertTrue(result["hits"])
        for row in result["hits"]:
            self.assertEqual(row["digest"], digest)
            self.assertTrue(row["pending_update"])
            if row["evidence_quote"]:
                self.assertEqual(row["evidence_quote"], previous[row["evidence_start"]:row["evidence_end"]])
        self.assertEqual(search_v1.search(self.db, "quasar", mode="exact")["hits"], [])
        self.publish("Revised quasar result.")
        self.assertEqual(search_v1.search(self.db, "sodium", mode="exact")["hits"], [])
        self.assertEqual(search_v1.search(self.db, "quasar", mode="exact")["hits"][0]["digest"], new)

    def test_review_status_changes_survive_a_rebuild(self):
        text = "The quasar's measured velocity is 4."
        digest = self.put(text)
        self.publish(text)
        self.build()
        with library._connection(self.db) as conn:
            ordinal = conn.execute("SELECT ordinal FROM entries WHERE source_id='paper'").fetchone()[0]
        library.review(self.db, "paper", digest, ordinal, "contradicted", "Check the calibration")
        hits = search_v1.search(self.db, "quasar", mode="exact")["hits"]
        entry = next(h for h in hits if h["target_kind"] == "entry")
        self.assertEqual(entry["review_status"], "contradicted")
        self.build()
        dense = search_v1.search(self.db, "天体", encoder=self.encoder)["hits"]
        self.assertEqual(next(h for h in dense if h["target_kind"] == "entry")["review_status"], "contradicted")

    def test_overlapping_indexed_spans_cover_pages_and_do_not_cross_boundaries(self):
        first, second = "x" * 1570 + "quasar" + "x" * 320, "sodium " * 250
        text = first + "\n[PDF 2]\n" + second
        self.put(text, ranges=[{"page": 1, "start":0,"end":len(first)},
                               {"page": 2, "start":text.index(second),"end":len(text)}])
        self.build()
        with search_index.connection(self.db) as conn:
            spans = [(r[0], r[1]) for r in conn.execute("SELECT start,end FROM chunks WHERE target='passage' ORDER BY start")]
        self.assertTrue(any(a < 1570 < b for a, b in spans))
        self.assertEqual(spans[0][0], 0)
        self.assertEqual(spans[-1][1], len(text.rstrip()))
        self.assertTrue(all(b <= len(first) or a >= text.index(second) for a,b in spans))
        self.assertTrue(any(b1 > a2 for (_,b1),(a2,_) in zip(spans,spans[1:])))

    def test_raw_scan_and_fts_return_equal_exact_hits(self):
        self.put("这篇文章描述离散实验。")
        self.put("另一个实验。", kind="note", sid="memo")
        indexed = search_v1.search(self.db, "实验", mode="exact")["hits"]
        with patch("store.keyword_index.available", return_value=False):
            scan = search_v1.search(self.db, "实验", mode="exact")["hits"]
        self.assertEqual(indexed, scan)
        self.assertEqual({h["source_id"] for h in indexed},{"paper","memo"})


if __name__ == "__main__":
    unittest.main()
