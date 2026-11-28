"""File identity, source lifecycle, and stable scan continuation tests."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import worker
from store import files, library


def sample_pdf(variant=b""):
    # Page one actually contains a line that looks like the plugin's visual page marker.
    def stream(lines):
        text = b"BT /F1 10 Tf 20 100 Td 12 TL " + b" T* ".join(b"("+line+b") Tj" for line in lines) + b" ET"
        return b"<< /Length %d >>\nstream\n%s\nendstream" % (len(text), text)
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 2 /Kids [3 0 R 5 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources << /Font << /F1 7 0 R >> >> /Contents 4 0 R >>",
        stream([b"First", b"[PDF 99]", b"Still on page one."]),
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources << /Font << /F1 7 0 R >> >> /Contents 6 0 R >>",
        stream([b"Second page."]),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    payload = bytearray(b"%PDF-1.4\n%" + variant + b"\n")
    offsets = [0]
    for number, obj in enumerate(objs, 1):
        offsets.append(len(payload))
        payload += b"%d 0 obj\n%s\nendobj\n" % (number, obj)
    xref = len(payload)
    payload += b"xref\n0 %d\n0000000000 65535 f \n" % len(offsets)
    for offset in offsets[1:]:
        payload += b"%010d 00000 n \n" % offset
    return bytes(payload + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(offsets), xref))


class FileSync(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "docs"
        self.folder.mkdir()
        self.db = str(self.root / "wiki.sqlite")

    def add_file(self, path, **args):
        return worker.import_file(self.db, {"path": str(path), **args})

    def scan(self, **args):
        return worker.sync(self.db, {"directory": str(self.folder), **args})

    def test_register_all_crosses_default_page_without_returning_unbounded_items(self):
        for i in range(42):
            (self.folder / f"item-{i}.txt").write_text(f"Unique source {i}.", encoding="utf-8")
        (self.folder / "damaged.txt").write_bytes(b"\xff")
        with patch.object(worker.os, "walk", wraps=os.walk) as walk:
            result = self.scan(register_all=True)
            self.assertEqual(walk.call_count, 1)
        self.assertIsNone(result["next_cursor"])
        self.assertEqual(result["items"], [])
        self.assertEqual(result["counts"]["added"], 42)
        self.assertEqual(result["counts"]["errors"], 1)
        self.assertEqual(library.status(self.db)["counts"]["pending"], 42)
        self.assertEqual(self.scan(register_all=True)["counts"]["unchanged"], 42)
        with self.assertRaises(ValueError):
            self.scan(register_all=True, limit=5)

    def test_same_length_edit_restoring_mtime_and_forced_verification(self):
        path = self.folder / "article.txt"
        path.write_bytes(b"red")
        a = self.add_file(path)
        times = path.stat()
        path.write_bytes(b"tan")
        os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))
        b = self.scan()["items"][0]
        self.assertEqual((b["change"], b["source_id"]), ("updated", a["source_id"]))
        self.assertNotEqual(a["digest"], b["digest"])
        with patch.object(worker.files, "cached", side_effect=AssertionError("must hash during verify")):
            self.assertEqual(self.add_file(path, verify=True)["change"], "unchanged")

    def test_cursor_survives_deletion_of_an_earlier_path(self):
        for name in ("a", "b", "c"):
            (self.folder / (name + ".txt")).write_text(name, encoding="utf-8")
        first = self.scan(limit=2)
        (self.folder / "a.txt").unlink()
        last = self.scan(limit=2, cursor=first["next_cursor"])
        self.assertEqual([item["title"] for item in last["items"]], ["c"])
        self.assertIsNone(last["next_cursor"])

    def test_untrusted_filesystem_falls_back_to_raw_bytes(self):
        path = self.folder / "coarse.txt"
        weak = files.FileState("", "weak:6:constant", False)
        with patch.object(files, "file_state", return_value=weak):
            path.write_bytes(b"before")
            initial = self.add_file(path)
            path.write_bytes(b"after!")
            updated = self.add_file(path)
        self.assertEqual(updated["change"], "updated")
        self.assertNotEqual(initial["digest"], updated["digest"])

    def test_different_file_at_known_path_needs_explicit_identity(self):
        path = self.folder / "study.txt"
        path.write_bytes(b"old work")
        record = self.add_file(path)
        with path.open("rb") as opened:
            state = files.file_state(opened)
        replacement = self.folder / "new.txt"
        replacement.write_bytes(b"new work")
        os.replace(replacement, path)
        if state.identity:
            with self.assertRaisesRegex(ValueError, "different file"):
                self.add_file(path)
        accepted = self.add_file(path, source_id=record["source_id"])
        self.assertEqual(accepted["change"], "updated")

    def test_rename_copy_conflict_and_persistent_exclusion(self):
        original = self.folder / "first.md"
        original.write_text("Observed outcome.", encoding="utf-8")
        sid = self.add_file(original)["source_id"]
        copy = self.folder / "copy.md"
        shutil.copy2(original, copy)
        duplicate = self.add_file(copy)
        self.assertEqual((duplicate["source_id"], duplicate["change"]), (sid, "duplicate"))
        moved = self.folder / "renamed.md"
        original.rename(moved)
        self.assertEqual(self.add_file(moved)["change"], "moved")
        self.assertEqual(library.status(self.db)["counts"]["pending"], 1)
        copy.write_text("Independent edit.", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "differs"):
            self.add_file(copy)
        self.assertEqual(self.add_file(copy, source_id="separate")["source_id"], "separate")
        self.assertEqual(library.status(self.db)["counts"]["pending"], 2)
        library.remove(self.db, sid)
        extra = self.folder / "extra.md"
        shutil.copy2(moved, extra)
        self.assertEqual(self.scan()["counts"]["excluded"], 2)
        restored = self.add_file(extra)
        self.assertEqual(restored["source_id"], sid)
        self.assertEqual(library.status(self.db)["counts"]["pending"], 2)

    def test_concurrent_byte_identical_imports_share_one_source(self):
        paths = [self.folder / (name + ".md") for name in ["p", "q"]]
        for path in paths:
            path.write_bytes(b"identical")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.add_file, paths))
        self.assertEqual(len({row["source_id"] for row in results}), 1)
        self.assertEqual(sorted(row["change"] for row in results), ["added", "duplicate"])

    def test_pdf_offsets_and_identical_text_in_distinct_binary_papers(self):
        path = self.folder / "one.pdf"
        path.write_bytes(sample_pdf())
        try:
            a = self.add_file(path)
        except ValueError as exc:
            if "requires pypdf" in str(exc):
                self.skipTest(str(exc))
            raise
        with patch.object(worker, "pdf_text", side_effect=AssertionError("should not parse PDF again")):
            with path.open("rb") as source:
                state = files.file_state(source)
            if state.reliable:
                with patch("tempfile.SpooledTemporaryFile", side_effect=AssertionError("read cached PDF content")):
                    self.assertEqual(self.add_file(path)["change"], "unchanged")
            self.assertEqual(self.add_file(path, verify=True)["change"], "unchanged")
        b = self.folder / "two.pdf"
        b.write_bytes(sample_pdf(b"distinct source metadata"))
        other = self.add_file(b)
        self.assertNotEqual(a["source_id"], other["source_id"])
        self.assertEqual(a["digest"], other["digest"])
        result = library.read_source(self.db, a["source_id"])
        self.assertIn("[PDF 99]", result["content"])
        self.assertEqual([p["page"] for p in result["page_ranges"]], [1, 2])
        first = next(p for p in result["page_ranges"] if p["page"] == 1)
        self.assertIn("Still on page one.", result["content"][first["start"]:first["end"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
