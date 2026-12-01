import hashlib
import io
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from store import library, pdf_ast, workspace_migrate


class SourceStructureTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.db = str(Path(self.folder.name) / "library.sqlite3")

    def stage(self, sid, title, body):
        digest = hashlib.sha256(body.encode()).hexdigest()
        library.put(self.db, sid, "paper", title, body, digest)
        return digest

    def publish(self, sid, title, body, problem, quote, method="baseline"):
        digest = self.stage(sid, title, body)
        part = library.read_source(self.db, sid)
        library.checkpoint(
            self.db,
            sid,
            digest,
            0,
            len(body),
            part["receipt"],
            quote,
            [{"problem": problem, "method": method, "claim": quote, "evidence": quote}],
        )
        library.finalize(self.db, sid, digest)
        return digest

    def test_sections_exact_unicode_offsets_hierarchy_and_citation_path(self):
        target = "Evaluation of Sparse Islands"
        self.publish("a", target, "Island result.", "Unrelated topic", "Island result.", method="island")
        body = "# Methods\n## Data\n🧪 Moon result.\n# References\n[1] Author. Evaluation of Sparse Islands. 2021."
        digest = self.publish(
            "b", "Lunar Experiments", body, "Lunar targeting", "Moon result.", method="lunar"
        )
        structure = pdf_ast.sections(self.db, "b")
        self.assertEqual(structure["digest"], digest)
        self.assertEqual(structure["sections"][1]["parent_ordinal"], 0)
        reference = structure["references"][0]
        self.assertEqual(body[reference["start"] : reference["end"]], reference["raw"])
        self.stage("b", "Lunar Experiments", "# Methods\nRevised text.")
        self.assertEqual(pdf_ast.sections(self.db, "b")["digest"], digest)
        cutoff = library.read_source(self.db, "b")
        library.checkpoint(
            self.db,
            "b",
            cutoff["digest"],
            0,
            cutoff["end_offset"],
            cutoff["receipt"],
            "No results",
            [],
            no_findings_reason="No measurements.",
        )
        library.finalize(self.db, "b", cutoff["digest"])
        with self.assertRaisesRegex(ValueError, "snapshot"):
            pdf_ast.sections(self.db, "b", digest)


    def test_incomplete_layout_page_falls_back_at_its_physical_position(self):
        class Document(list):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

        pages = Document(
            [
                SimpleNamespace(get_text=lambda *a, **kw: "first"),
                SimpleNamespace(get_text=lambda *a, **kw: "recovered line"),
            ]
        )
        with patch.dict(
            "sys.modules",
            {
                "pymupdf": SimpleNamespace(open=lambda **kw: pages),
                "pymupdf4llm": SimpleNamespace(
                    to_markdown=lambda *a, **kw: [{"text": "# First"}, {"text": ""}]
                ),
            },
        ):
            text, warnings, ranges = pdf_ast.pdf_text(io.BytesIO(b"fixture"), None)
        self.assertEqual([v["page"] for v in ranges], [1, 2])
        self.assertEqual(text[ranges[1]["start"] : ranges[1]["end"]], "recovered line")
        self.assertTrue(warnings)

    def test_interrupted_v1_migration_rolls_back_entire_backfill(self):
        self.publish("a", "Source A", "One trace.", "Problem A", "One trace.")
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("DROP TABLE source_sections")
            conn.execute("DROP TABLE source_references")
            conn.execute("UPDATE entries SET problem_key=''")
            conn.execute("PRAGMA user_version=1")
        with patch.object(pdf_ast, "index_snapshot", side_effect=RuntimeError("injected interruption")):
            target = Path(self.folder.name)/"new.sqlite3"
            with self.assertRaisesRegex(RuntimeError, "interruption"):
                workspace_migrate.migrate(self.db,target,Path(self.folder.name)/"first-backup.sqlite3")
            self.assertFalse(target.exists())
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT problem_key FROM entries").fetchone()[0], "")
            self.assertIsNone(
                conn.execute("SELECT 1 FROM sqlite_master WHERE name='source_sections'").fetchone()
            )
        workspace_migrate.migrate(self.db,target,Path(self.folder.name)/"next-backup.sqlite3")
        self.assertEqual(library.compare(str(target), "Problem A")["source_count"], 1)


if __name__ == "__main__":
    unittest.main()
