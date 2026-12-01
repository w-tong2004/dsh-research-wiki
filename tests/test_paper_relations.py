from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from store import ccfa_builtin, knowledge, library, paper_relations


class PaperRelationsTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = str(Path(folder.name) / "papers.sqlite3")

    def stage(self, sid, title, body):
        digest = sha256(body.encode()).hexdigest()
        library.put(self.db, sid, "paper", title, body, digest)
        return digest

    def publish(self, sid, title, body):
        digest = self.stage(sid, title, body)
        part = library.read_source(self.db, sid)
        statement = "Measured result."
        library.checkpoint(self.db, sid, digest, 0, len(body), part["receipt"], statement,
                           [{"claim": statement, "problem": "Repeatability", "evidence": statement}])
        library.finalize(self.db, sid, digest)
        return digest

    def test_overview_reduction_preserves_direct_pair_and_exact_passage(self):
        title_a, title_b = "Control System Foundations", "Measured Intervention Outcomes"
        self.publish("a", title_a, "Published: 2018\nMeasured result.")
        self.publish("b", title_b, f"Measured result.\n# References\n[1] Author. {title_a}. 2018.")
        body = f"Measured result.\n# References\n[1] Author. {title_a}. 2018.\n[2] Author. {title_b}. (2021)."
        self.publish("c", "Evaluation under Resource Limits", body)
        graph = paper_relations.lineage(self.db)
        visible = {(edge["source_id"], edge["target_id"]) for edge in graph["citations"]}
        self.assertEqual(visible, {("b", "a"), ("c", "b")})
        self.assertEqual(graph["omitted_citations"], 1)
        rows = {row["source_id"]: row for row in graph["papers"]}
        self.assertEqual([rows[sid]["depth"] for sid in "abc"], [0, 1, 2])
        self.assertEqual([rows[sid]["year"] for sid in "abc"], [2018, 2021, None])
        self.assertEqual(rows["b"]["year_basis"], "bibliography")
        self.assertEqual(rows["a"]["cited_by_count"], 2)
        focused = paper_relations.lineage(self.db, query="different title", source_id="c")
        self.assertIn(("c", "a"), {(e["source_id"], e["target_id"]) for e in focused["citations"]})
        first = paper_relations.relations(self.db, "c", limit=1)
        self.assertEqual(first["counts"], {"upstream": 2, "downstream": 0, "disagreements": 0})
        self.assertEqual(first["next_offset"], 1)
        edge = first["upstream"][0]["citation"]
        self.assertEqual(edge["quote"], body[edge["start"]:edge["end"]])
        self.assertIsNone(paper_relations.relations(self.db, "c", offset=1)["next_offset"])

    def test_cycles_group_in_one_column(self):
        title_a, title_b = "Control System Foundations", "Measured Intervention Outcomes"
        self.publish("a", title_a, f"Measured result.\n# References\n[1] Author. {title_b}.")
        self.publish("b", title_b, f"Measured result.\n# References\n[1] Author. {title_a}.")
        graph = paper_relations.lineage(self.db)
        self.assertEqual({paper["depth"] for paper in graph["papers"]}, {0})
        self.assertEqual(graph["cyclic_citations"], 2)
        self.assertTrue(all(edge["cyclic"] for edge in graph["citations"]))

    def test_default_selection_connects_highly_cited_paper_to_a_real_citer(self):
        title_a, title_b = "Control System Foundations", "Measured Intervention Outcomes"
        self.publish("a", title_a, "Measured result.")
        self.publish("b", title_b, "Measured result.")
        for source, target in (("alpha", title_a), ("beta", title_a), ("gamma", title_b)):
            self.publish(source, f"Evidence from {source} trials", f"Measured result.\n# References\n[1] Author. {target}.")
        graph = paper_relations.lineage(self.db, limit=2)
        self.assertEqual(len(graph["papers"]), 2)
        self.assertEqual(len(graph["citations"]), 1)
        self.assertEqual(graph["citations"][0]["target_id"], "a")

    def test_pending_papers_project_scope_and_stale_comparisons(self):
        a = self.publish("a", "Control System Foundations", "Measured result.")
        b = self.publish("b", "Measured Intervention Outcomes", "Measured result.")
        self.stage("pending", "Pending Source Title", "Measured result.")
        pending = paper_relations.relations(self.db, "pending")
        self.assertEqual(pending["paper"]["status"], "pending")
        self.assertEqual(pending["upstream"], [])
        self.assertEqual(paper_relations.lineage(self.db, query="Pending")["total_papers"], 1)

        ccfa_builtin.dispatch(self.db, "ccfa_project", {"project_id": "demo", "title": "Demo"})
        ccfa_builtin.dispatch(self.db, "ccfa_claim", {"project_id": "demo", "text": "Claim",
                                                     "refs": [{"source_id": "a", "digest": a, "ordinal": 0}]})
        self.assertEqual([p["source_id"] for p in paper_relations.lineage(self.db, project_id="demo")["papers"]], ["a"])
        recorded = knowledge.save_disagreement(self.db, "Compare outcomes", "candidate", "Check task conditions", [
            {"source_id": "a", "digest": a, "ordinal": 0, "direction": "positive"},
            {"source_id": "b", "digest": b, "ordinal": 0, "direction": "negative"},
        ])
        self.assertEqual(paper_relations.lineage(self.db)["disagreements"][0]["disagreement_id"], recorded["disagreement_id"])
        self.stage("a", "Control System Foundations", "Revised conditions.")
        latest = paper_relations.relations(self.db, "b")["disagreements"][0]
        self.assertEqual(latest["effective_status"], "needs_review")
        self.assertEqual(latest["paper"]["source_id"], "a")
        self.assertEqual(paper_relations.lineage(self.db, project_id="demo")["papers"], [])


if __name__ == "__main__":
    unittest.main()
