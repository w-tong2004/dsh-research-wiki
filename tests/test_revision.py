"""Coverage, published-snapshot, and evidence regression checks."""

from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from store import library


def digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


class RevisionsTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix="wiki-revisions-")
        self.addCleanup(directory.cleanup)
        self.db = str(Path(directory.name) / "test.sqlite")
        self.pdf = str(Path(directory.name) / "test.pdf")

    def stage(self, text, ranges=None):
        file_info = {"path_key": self.pdf, "stamp": digest(text)} if ranges else None
        return library.put(self.db, "paper", "paper", "Paper title", text, digest(text), file_info, ranges)

    def read(self, text, **kwargs):
        return library.read_source(self.db, "paper", digest=digest(text), **kwargs)

    def ack(self, chunk, entries, reason=None, assessments=None):
        return library.checkpoint(self.db, "paper", chunk["digest"], chunk["offset"], chunk["end_offset"],
                                  chunk["receipt"], "Segment summary", entries, reason, assessments)

    def test_receipt_draft_pagination_and_explicit_empty_finish(self):
        text = "文献内容。只包含目录。还有一段。"
        self.stage(text)
        first = self.read(text, limit=7)
        second = self.read(text, offset=first["next_offset"])
        self.assertEqual(library.progress(self.db, "paper")["covered_chars"], 0)
        with self.assertRaisesRegex(ValueError, "incomplete coverage"):
            library.commit(self.db, "paper", digest(text), "premature", [], "nothing")
        with self.assertRaisesRegex(ValueError, "receipt"):
            self.ack({**first, "receipt": "invalid"}, [], "table of contents")
        with self.assertRaisesRegex(ValueError, "explicit no_findings_reason"):
            self.ack(first, [])
        self.assertEqual(self.ack(second, [], "no source finding")["next_read_offset"], 0)
        self.assertTrue(self.ack(first, [], "table of contents")["complete"])
        first_page = library.progress(self.db, "paper", limit=1, include_entries=True)
        self.assertEqual(first_page["next_offset"], 1)
        self.assertEqual(first_page["checkpoints"][0]["entries"], [])
        second_page = library.progress(self.db, "paper", offset=1, include_entries=True)
        self.assertEqual(second_page["checkpoints"][0]["no_findings_reason"], "no source finding")
        finished = library.finalize(self.db, "paper", digest(text))
        self.assertEqual(finished["status"], "ready")
        self.assertIn("table of contents", library.get_source_metadata(self.db, "paper")["no_findings_reason"])

    def test_discussion_notes_are_linked_to_a_specific_paper_revision(self):
        original = "The evaluation uses a fixed budget."
        paper = self.stage(original)
        self.ack(self.read(original), [], "description only")
        library.finalize(self.db, "paper", paper["digest"])
        self.assertEqual(library.discussion_notes(self.db, "paper")["notes"], [])
        note = library.discussion_save(self.db, "paper", paper["digest"], "讨论判断：预算限制了结论范围。")
        replay = library.discussion_save(self.db, "paper", paper["digest"], "讨论判断：预算限制了结论范围。\r\n")
        self.assertEqual(note["source_id"], replay["source_id"])
        self.assertFalse(replay["changed"])
        self.assertEqual(note["status"], "ready")
        self.assertEqual(note["entry_count"], 0)
        self.assertEqual(library.page(self.db, "source", "paper")["discussions"][0]["source_id"], note["source_id"])
        self.assertEqual(library.read_source(self.db, note["source_id"])["content"], "讨论判断：预算限制了结论范围。")
        with self.assertRaisesRegex(ValueError, "discussion_save"):
            library.put(self.db, note["source_id"], "paper", "Wrong kind", "Other text", digest("Other text"))
        changed = library.discussion_save(self.db, "paper", paper["digest"], "待核对：测试集覆盖率。",
                                          source_id=note["source_id"], expected_digest=note["digest"])
        self.assertEqual(changed["source_id"], note["source_id"])
        with self.assertRaisesRegex(ValueError, "digest has changed"):
            library.discussion_save(self.db, "paper", paper["digest"], "Lost concurrent edit",
                                    source_id=note["source_id"], expected_digest=note["digest"])
        updated = self.stage("The updated version uses a different budget.")
        self.assertTrue(library.discussion_notes(self.db, "paper")["notes"][0]["paper_changed"])
        clarified = library.discussion_save(self.db, "paper", updated["digest"], "待核对：原来的测试集覆盖率。",
                                            source_id=note["source_id"], expected_digest=changed["digest"])
        self.assertEqual(clarified["paper_digest"], paper["digest"])
        with self.assertRaisesRegex(ValueError, "paper revision has changed"):
            library.discussion_save(self.db, "paper", paper["digest"], "Old revision")
        self.assertTrue(library.remove(self.db, "paper", expected_digest=updated["digest"]))
        self.assertEqual(library.read_source(self.db, note["source_id"])["content"], "待核对：原来的测试集覆盖率。")

    def test_staged_update_keeps_old_publication_and_rejects_stale_work(self):
        old, new = "The initial study used an older setup.", "The new study changed the setup."
        self.stage(old)
        initial = self.read(old)
        self.ack(initial, [{"problem": "Setup", "claim": "Older setup", "evidence": old}])
        library.finalize(self.db, "paper", digest(old))
        self.stage(new)
        old_entry = library.compare(self.db, "Setup")["entries"][0]
        self.assertTrue(old_entry["pending_update"])
        self.assertEqual(old_entry["current_digest"], digest(new))
        self.assertEqual(self.read(old)["content"], old)
        self.assertIsNone(self.read(old)["receipt"])
        self.assertEqual(library.read_source(self.db, "paper")["content"], new)
        self.assertIn("当前版本待更新", library.page(self.db, "source", "paper")["markdown"])
        with self.assertRaisesRegex(ValueError, "digest has changed"):
            self.ack(initial, [], "stale attempt")
        self.ack(self.read(new), [{"problem": "Setup", "claim": "Different setup", "evidence": new}])
        library.finalize(self.db, "paper", digest(new))
        self.assertEqual(library.compare(self.db, "Setup")["entries"][0]["evidence"], new)
        historic = self.read(old)
        self.assertEqual((historic["snapshot"], historic["content"], historic["evidence_receipt"]),
                         ("historical", old, initial["receipt"]))
        self.assertTrue(library.remove(self.db, "paper"))
        self.assertFalse(library.search(self.db, "Setup")["entries"])
        with closing(sqlite3.connect(self.db)) as conn:
            for table in ("sources", "entries", "checkpoints", "source_pages", "prior_publications"):
                self.assertEqual(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_keeps_entire_checkpoint_set_and_published_review(self):
        text = "The original passage records two observations."
        self.stage(text)
        chunk = self.read(text)
        candidate = {"problem": "Records", "claim": "Two observations", "evidence": text}
        self.ack(chunk, [candidate])
        with self.assertRaisesRegex(ValueError, "complete set"):
            library.commit(self.db, "paper", digest(text), "Summary", [], "removed candidate")
        with self.assertRaisesRegex(ValueError, "complete set"):
            library.commit(self.db, "paper", digest(text), "Summary", [{**candidate, "claim": "New claim"}])
        self.assertTrue(library.commit(self.db, "paper", digest(text), "First summary", [candidate, candidate])["changed"])
        library.review(self.db, "paper", digest(text), 0, "supported", "Reviewed separately")
        with self.assertRaisesRegex(ValueError, "already published"):
            self.ack(chunk, [], "attempted replacement")
        self.assertFalse(library.commit(self.db, "paper", digest(text), "Changed summary", [candidate])["changed"])
        summary = library.search(self.db, "First summary")["summaries"][0]["summary"]
        self.assertEqual(summary, "First summary")
        self.assertEqual(library.compare(self.db, "Records")["entries"][0]["review_status"], "supported")

    def test_pdf_offsets_ambiguous_quotes_and_review(self):
        first = "[PDF 1]\nMethod A yielded 80%.\n"
        second = "[PDF 2]\n[PDF 99]\nMethod B yielded 80%."
        text = first + second
        self.stage(text, [{"page": 1, "start": 0, "end": len(first)},
                          {"page": 2, "start": len(first), "end": len(text)}])
        chunk = self.read(text)
        entry = {"method": "Method B", "claim": "80%", "evidence": "yielded 80%"}
        with self.assertRaisesRegex(ValueError, "occurs more than once"):
            self.ack(chunk, [entry])
        with self.assertRaisesRegex(ValueError, "requested page"):
            self.ack(chunk, [{**entry, "evidence_page": 99}])
        with self.assertRaisesRegex(ValueError, "60%"):
            self.ack(chunk, [{**entry, "evidence_page": 2, "claim": "60%"}])
        self.ack(chunk, [{**entry, "evidence_page": 2}], assessments=[
            {"status": "insufficient", "reason": "The quote does not name the metric."}
        ])
        library.finalize(self.db, "paper", digest(text))
        found = library.search(self.db, "Method B")["entries"][0]
        self.assertEqual(found["evidence_page"], 2)
        self.assertTrue(found["evidence_page_verified"])
        self.assertEqual(found["evidence_start"], text.rindex(entry["evidence"]))
        self.assertEqual(found["review_status"], "insufficient")
        self.assertEqual(found["reviewer"], "model")
        self.assertIn("证据不足", library.page(self.db, "source", "paper")["markdown"])
        self.assertEqual(found["review_status"], "insufficient")
        library.review(self.db, "paper", digest(text), found["ordinal"], "insufficient", "Checked manually")
        library.finalize(self.db, "paper", digest(text))
        self.assertEqual(library.search(self.db, "Method B")["entries"][0]["reviewer"], "human")

    def test_legacy_read_is_unchanged_before_first_migration(self):
        old = "Shared historical observation."
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute(library._SOURCES_SQL)
            conn.execute(library._ENTRIES_SQL)
            conn.execute("INSERT INTO sources VALUES (?, ?, ?, ?, ?, 'ready', ?, 1)",
                         ("paper", "paper", "Legacy", old, digest(old), "Old summary"))
            conn.execute("""INSERT INTO entries VALUES (?, 0, 'Historical', '', '', 'Observation',
                         '', ?, 0, 3, '')""", ("paper", old))
        found = library.compare(self.db, "Historical")["entries"][0]
        self.assertEqual(found["review_status"], "unreviewed")
        self.assertFalse(found["evidence_page_verified"])
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertIsNone(conn.execute("SELECT name FROM sqlite_master WHERE name='published_sources'").fetchone())
        self.stage("A changed source with no imported evidence yet.")
        self.assertEqual(self.read(old)["content"], old)
        self.assertTrue(library.compare(self.db, "Historical")["entries"][0]["pending_update"])


if __name__ == "__main__":
    unittest.main()
