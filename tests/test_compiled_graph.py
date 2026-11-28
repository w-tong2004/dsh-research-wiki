import hashlib
import io
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from store import graph_search, knowledge, library, ontology, pdf_ast, wiki_compiler


class CompiledGraphTest(unittest.TestCase):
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
        graph = graph_search.search(self.db, "Lunar targeting")
        hit = next(item for item in graph["entries"] if item["source_id"] == "a")
        self.assertEqual(hit["path"][-2:], ["source:a", f"entry:a:{hit['digest']}:0"])
        self.assertEqual(hit["evidence"], "Island result.")
        self.assertTrue(any(edge["type"] == "cites" for edge in graph["edges"]))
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

    def test_incremental_wiki_preserves_edits_and_only_removes_retired_generated_files(self):
        self.publish("a", "Test source", "Measured outcome.", "Budget", "Measured outcome.")
        first = wiki_compiler.compile_wiki(self.db)
        root = Path(first["directory"])
        paper = next((root / "sources").glob("*.md"))
        concept = next((root / "problems").glob("*.md"))
        text = concept.read_text(encoding="utf8")
        self.assertIn("#^entry-0", text)
        self.assertIn("Measured", text)
        self.assertIn("^entry-0", paper.read_text(encoding="utf8"))
        mtime = paper.stat().st_mtime_ns
        self.assertEqual(wiki_compiler.compile_wiki(self.db)["written"], 0)
        self.assertEqual(paper.stat().st_mtime_ns, mtime)
        concept.write_text("hand edited", encoding="utf8")
        self.assertEqual(wiki_compiler.lint(self.db)["counts"]["edited_page"], 1)
        library.remove(self.db, "a")
        result = wiki_compiler.compile_wiki(self.db)
        self.assertEqual(len(result["conflicts"]), 1)
        self.assertEqual(concept.read_text(encoding="utf8"), "hand edited")
        self.assertFalse(paper.exists())

    def test_v1_backfill_and_reversible_alignment(self):
        self.publish("a", "Old source", "# Abstract\nA result.", "memory reuse", "A result.")
        self.publish("b", "Another source", "B result.", "reusing memory", "B result.")
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE entries SET problem_key='' WHERE source_id='a'")
            for table in (
                "source_sections",
                "source_references",
                "wiki_concepts",
                "wiki_concept_vectors",
                "wiki_alignment_reviews",
            ):
                conn.execute(f"DROP TABLE {table}")
            conn.execute("PRAGMA user_version=1")
        self.assertEqual(pdf_ast.sections(self.db, "a")["sections"][0]["title"], "Abstract")
        with patch.object(ontology, "_vectors", return_value=None):
            clusters = ontology.rebuild(self.db)
            self.assertEqual(clusters["labels"], 2)
            hit = ontology.suggest(self.db, "problem", "memory reuse")["candidates"][0]
            self.assertEqual(hit["decision"], "existing")
        with library._connection(self.db) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 2)
            self.assertEqual(conn.execute("SELECT count(*) FROM source_sections").fetchone()[0], 2)
            self.assertEqual(
                conn.execute("SELECT problem_key FROM entries WHERE source_id='a'").fetchone()[0],
                "memory reuse",
            )
        self.assertTrue(
            ontology.align(self.db, "problem", "reusing memory", "equivalent", "memory reuse")["changed"]
        )
        self.assertEqual(library.compare(self.db, "memory reuse")["source_count"], 2)
        self.assertTrue(knowledge.remove_alias(self.db, "problem", "reusing memory")["removed"])
        self.assertEqual(library.compare(self.db, "memory reuse")["source_count"], 1)

    def test_reviewed_non_equivalence_survives_reverse_and_ambiguous_predictions(self):
        self.publish("a", "Study one", "First result.", "A memory budget", "First result.")
        self.publish("b", "Study two", "Second result.", "B memory budget", "Second result.")
        first, second = "A memory budget", "B memory budget"
        ontology.align(self.db, "problem", first, "distinct", second)

        def hit(name, score):
            return {
                "canonical": name,
                "canonical_key": name.casefold(),
                "score": score,
                "model": "dense+sparse",
            }

        predicted = {"model": "dense+sparse", "candidates": [hit(first, 0.99)]}
        with patch.object(ontology, "suggest", return_value=predicted):
            self.assertFalse(ontology.align(self.db, "problem", second)["changed"])
        self.assertEqual(
            ontology.align(self.db, "problem", second, "equivalent", first)["decision"], "review_conflict"
        )
        predicted["candidates"].append(hit(second, 0.985))
        with patch.object(ontology, "suggest", return_value=predicted):
            self.assertEqual(ontology.align(self.db, "problem", "ambiguous budget")["decision"], "review")
        self.assertEqual(library.compare(self.db, first)["source_count"], 1)

    def test_invalid_or_disputed_findings_cannot_bridge_pagerank(self):
        first = self.publish("a", "Source A", "One trace.", "Anchor A", "One trace.", "Only one method")
        self.publish("b", "Source B", "Two traces.", "Anchor B", "Two traces.", "Only two methods")
        hist = self.publish(
            "bridge",
            "Source bridge",
            "Rejected connection.",
            "Anchor A",
            "Rejected connection.",
            "Only two methods",
        )
        library.review(
            self.db, "bridge", hist, 0, "contradicted", "The quoted passage reports an unrelated trial."
        )
        hits = graph_search.search(
            self.db, "Anchor A", seed_entries=[{"source_id": "a", "digest": first, "ordinal": 0}]
        )
        self.assertNotIn("bridge", [r["source_id"] for r in hits["entries"]])
        with library._connection(self.db, write=True) as conn:
            conn.execute(
                "UPDATE entries SET review_status='unreviewed',evidence_start=100 WHERE source_id='bridge'"
            )
        with library._connection(self.db) as conn:
            self.assertNotIn(f"entry:bridge:{hist}:0", graph_search._graph(conn)[0])

    def test_first_lint_and_unmarked_file_never_overwritten(self):
        self.publish("a", "Source A", "One trace.", "Problem A", "One trace.")
        self.assertGreaterEqual(wiki_compiler.lint(self.db)["counts"]["uncompiled_page"], 2)
        result = wiki_compiler.compile_wiki(self.db)
        root = Path(result["directory"])
        page = root / "index.md"
        page.write_text("personal index", "utf-8")
        manifest = root / ".research-wiki-manifest.json"
        records = json.loads(manifest.read_text("utf-8"))
        records["index.md"] = hashlib.sha256(page.read_bytes()).hexdigest()
        manifest.write_text(json.dumps(records), "utf-8")
        self.assertIn("index.md", wiki_compiler.compile_wiki(self.db)["conflicts"])
        self.assertEqual(page.read_text("utf-8"), "personal index")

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
            with (
                self.assertRaisesRegex(RuntimeError, "interruption"),
                library._connection(self.db, write=True),
            ):
                pass
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT problem_key FROM entries").fetchone()[0], "")
            self.assertIsNone(
                conn.execute("SELECT 1 FROM sqlite_master WHERE name='source_sections'").fetchone()
            )
        with library._connection(self.db, write=True):
            pass
        self.assertEqual(library.compare(self.db, "Problem A")["source_count"], 1)

    def test_interrupted_compilation_then_source_revision_recovers_generated_files(self):
        self.publish("a", "Source A", "Initial trace.", "Study A", "Initial trace.")
        atomic = wiki_compiler._atomic

        def stop_after_source(path, data):
            atomic(path, data)
            if path.parent.name == "sources":
                raise OSError("simulated interruption")

        with (
            patch.object(wiki_compiler, "_atomic", stop_after_source),
            self.assertRaisesRegex(OSError, "interruption"),
        ):
            wiki_compiler.compile_wiki(self.db)
        self.publish("a", "Source A", "Changed trace.", "Study A", "Changed trace.")
        result = wiki_compiler.compile_wiki(self.db)
        self.assertEqual(result["conflicts"], [])
        page = next((Path(result["directory"]) / "sources").glob("*.md"))
        self.assertIn("Changed trace", page.read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
