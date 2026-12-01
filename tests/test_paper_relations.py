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
        first = paper_relations.relations(self.db, "c", limit=1)
        self.assertEqual(first["counts"], {"upstream": 2, "downstream": 0, "disagreements": 0})
        self.assertEqual(first["next_offset"], 1)
        edge = first["upstream"][0]["citation"]
        self.assertEqual(edge["quote"], body[edge["start"]:edge["end"]])
        self.assertIsNone(paper_relations.relations(self.db, "c", offset=1)["next_offset"])



    def test_pending_papers_project_scope_and_stale_comparisons(self):
        a = self.publish("a", "Control System Foundations", "Measured result.")
        b = self.publish("b", "Measured Intervention Outcomes", "Measured result.")
        self.stage("pending", "Pending Source Title", "Measured result.")
        pending = paper_relations.relations(self.db, "pending")
        self.assertEqual(pending["paper"]["status"], "pending")
        self.assertEqual(pending["upstream"], [])

        ccfa_builtin.dispatch(self.db, "ccfa_project", {"project_id": "demo", "title": "Demo"})
        ccfa_builtin.dispatch(self.db, "ccfa_claim", {"project_id": "demo", "text": "Claim",
                                                     "refs": [{"source_id": "a", "digest": a, "ordinal": 0}]})
        recorded = knowledge.save_disagreement(self.db, "Compare outcomes", "candidate", "Check task conditions", [
            {"source_id": "a", "digest": a, "ordinal": 0, "direction": "positive"},
            {"source_id": "b", "digest": b, "ordinal": 0, "direction": "negative"},
        ])
        self.stage("a", "Control System Foundations", "Revised conditions.")
        latest = paper_relations.relations(self.db, "b")["disagreements"][0]
        self.assertEqual(latest["effective_status"], "needs_review")
        self.assertEqual(latest["paper"]["source_id"], "a")


if __name__ == "__main__":
    unittest.main()
