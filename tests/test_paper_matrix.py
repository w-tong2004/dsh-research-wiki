"""Read-only survey grouping and versioned label evidence."""

from hashlib import sha256
from pathlib import Path
import tempfile
import unittest

from store import ccfa_builtin, knowledge, library, paper_matrix


class PaperMatrixTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="wiki-survey-")
        self.addCleanup(directory.cleanup)
        self.db = str(Path(directory.name) / "wiki.sqlite3")

    def publish(self, source_id, title, quote, *, method="", bibliography=""):
        quotes = [quote] if isinstance(quote, str) else quote
        body = "\n\n".join([title, *quotes])
        if bibliography:
            body += f"\n\nReferences\n[1] {bibliography}"
        digest = sha256(body.encode()).hexdigest()
        library.put(self.db, source_id, "paper", title, body, digest)
        chunk = library.read_source(self.db, source_id, limit=len(body))
        entries = [{"problem": "Memory use", "method": method, "evidence": passage,
                    "evidence_start": body.index(passage, len(title))} for passage in quotes]
        library.checkpoint(self.db, source_id, digest, chunk["offset"], chunk["end_offset"], chunk["receipt"],
                           "Reports the experiment.", entries)
        library.finalize(self.db, source_id, digest)
        return {"source_id": source_id, "digest": digest, "ordinal": 0}

    def test_tags_link_back_to_text_and_references_do_not_count_as_experiments(self):
        core_title = "LoCoMo for Memory Retrieval"
        self.publish("core", core_title, "我们在LoCoMo上用向量检索进行零样本评估。")
        self.publish("related", "A Followup on Retrieval", "We use reranking to predict responses.",
                     bibliography=f"{core_title}. 2024.")
        self.publish("other", "An Unrelated Evaluation", "VisualWebArena uses a fixed budget.")
        self.publish("split", "Two Distinct Experiments", ["We test LoCoMo in one experiment.",
                      "A separate experiment has a zero-shot setting."])
        result = paper_matrix.matrix(self.db)
        rows = {row["source_id"]: row for row in result["rows"]}
        grounded = rows["core"]["benchmarks"][0]
        self.assertEqual((grounded["id"], grounded["basis"]), ("locomo", "evidence"))
        self.assertEqual(rows["core"]["mechanisms"][0]["id"], "vector-retrieval")
        self.assertEqual(rows["core"]["theme"], "retrieval-use")
        self.assertEqual(rows["core"]["cited_by_count"], 1)
        self.assertEqual([tag["id"] for tag in rows["other"]["benchmarks"]], ["visualwebarena"])
        reference = rows["related"]["benchmarks"][0]
        self.assertEqual((reference["id"], reference["basis"]), ("locomo", "bibliography"))
        for tag in (grounded, reference):
            anchor = tag["evidence"][0]
            original = library.read_source(self.db, anchor["source_id"], digest=anchor["digest"],
                                           offset=anchor["evidence_start"],
                                           limit=anchor["evidence_end"] - anchor["evidence_start"])
            self.assertEqual(original["content"], anchor["evidence"])
        filtered = paper_matrix.matrix(self.db, benchmark="locomo", condition="zero-shot")
        self.assertEqual([row["source_id"] for row in filtered["rows"]], ["core"])
        self.assertEqual(next(x["count"] for x in result["benchmarks"] if x["id"] == "locomo"), 2)
        self.assertEqual([row["source_id"] for row in paper_matrix.matrix(self.db, query="ｌｏｃｏｍｏ")["rows"]],
                         ["core", "related", "split"])

    def test_matrix_counts_current_project_and_disagreement_links_without_writing(self):
        self.assertEqual(paper_matrix.matrix(self.db)["total"], 0)
        self.assertFalse(Path(self.db).exists())
        one = self.publish("one", "Graph Structured Memory", "We use a knowledge graph with fixed token budget.")
        two = self.publish("two", "Memory Retrieval and Search", "Retrieval succeeds on LongMemEval.")
        three = self.publish("three", "A Third Related Study", "The comparison also reports a follow-up result.")
        refs = [{**item, "direction": "neutral"} for item in (one, two, three)]
        knowledge.save_disagreement(self.db, "Different designs", "candidate", "Compare the reported conditions.", refs)
        ccfa_builtin.dispatch(self.db, "ccfa_project", {"project_id": "p", "title": "Example project"})
        ccfa_builtin.dispatch(self.db, "ccfa_claim", {"project_id": "p", "claim_id": "claim", "text": "Verify the graph.",
                              "state": "proposed", "refs": [one]})
        read_before = Path(self.db).read_bytes()
        project = paper_matrix.matrix(self.db, project_id="p")
        self.assertEqual([row["source_id"] for row in project["rows"]], ["one"])
        self.assertEqual(project["rows"][0]["project_ids"], ["p"])
        self.assertEqual(project["rows"][0]["disagreement_count"], 1)
        paged = paper_matrix.matrix(self.db, limit=1)
        self.assertEqual((paged["total"], paged["next_offset"]), (3, 1))
        self.assertNotEqual(paper_matrix.matrix(self.db, limit=1, offset=1)["rows"][0]["source_id"],
                            paged["rows"][0]["source_id"])
        self.assertEqual(Path(self.db).read_bytes(), read_before)
        changed = "A revised paper is awaiting extraction."
        library.put(self.db, "one", "paper", "Graph Structured Memory", changed, sha256(changed.encode()).hexdigest())
        self.assertEqual(paper_matrix.matrix(self.db, project_id="p")["rows"], [])
        updated = {row["source_id"]: row for row in paper_matrix.matrix(self.db)["rows"]}
        self.assertEqual(updated["one"]["disagreement_count"], 0)
        self.assertTrue(updated["one"]["pending_update"])
