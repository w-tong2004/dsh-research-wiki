from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import worker
from store import import_issues


class OcrWorkTests(unittest.TestCase):
    def test_whole_scan_is_queued_without_source_and_verified_reimport_clears_it(self):
        with TemporaryDirectory() as folder:
            db = str(Path(folder) / "master.db")
            pdf = Path(folder) / "a scan.pdf"
            pdf.write_bytes(b"synthetic image-only fixture")
            def run(action, **args):
                return worker.dispatch({"db": db, "action": action, "args": args})
            with patch.object(worker, "pdf_text", side_effect=ValueError("PDF has no extractable text.")):
                for attempt in range(2):
                    with self.assertRaisesRegex(ValueError, "extractable"):
                        run("import", path=str(pdf), kind="paper")
            pending = run("task_status")["import_issues"]
            self.assertEqual(len(pending), 1)
            self.assertEqual(pending[0]["name"], pdf.name)
            self.assertNotIn(folder, str(pending))
            self.assertEqual(run("search_v1", query="synthetic", mode="exact")["hits"], [])
            pdf.write_bytes(b"replaced with OCR-layer fixture")
            with patch.object(worker, "pdf_text", return_value=("Text after OCR", [], [])):
                run("import", path=str(pdf), kind="paper")
            self.assertEqual(run("task_status")["import_issues"], [])
            import_issues.record(db, pdf, pending[0]["updated_at"], "Late failing process")
            self.assertEqual(run("task_status")["import_issues"], [])
            self.assertTrue(run("search_v1", query="after OCR", mode="exact")["hits"])
