from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from store import ccfa_builtin, knowledge, library, paper_lineage, paper_relations, workspace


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



    def test_focused_map_pins_both_revisions_and_keeps_every_direction(self):
        a, b, c = "Control System Foundations", "Measured Intervention Outcomes", "Evaluation under Resource Limits"
        a_body = f"Measured result.\nReferences\n[1] {b}. 2022."
        aid = self.publish("a", a, a_body)
        bid = self.publish("b", b, f"Measured result.\nReferences\n[1] {a}. 2021.")
        self.publish("c", c, f"Measured result.\nReferences\n[1] {b}. 2022.")
        self.stage("body-only", "Paper Without Reference", f"We discussed {b}.")
        self.stage("merged", "Merged Reference Example", f"References\n[1] {b}. {c}.")
        first = paper_lineage.lineage(self.db, "a", aid, limit=1)
        self.assertEqual(first["total_papers"], 2)
        self.assertEqual(first["total_citations"], 2)
        edge, = first["citations"]
        self.assertEqual((edge["source_id"], edge["target_id"], edge["digest"], edge["target_digest"]),
                         ("a", "b", aid, bid))
        self.assertEqual(edge["quote"], a_body[edge["start"]:edge["end"]])
        other, = paper_lineage.lineage(self.db, "a", aid, offset=first["next_offset"])["citations"]
        self.assertEqual((other["source_id"], other["target_id"]), ("b", "a"))
        self.assertEqual(paper_lineage.lineage(self.db, "b")["total_citations"], 3)
        self.stage("duplicate", b, "Same title, distinct work.")
        self.assertEqual(paper_lineage.lineage(self.db, "a")["total_citations"], 1)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            paper_lineage.lineage(self.db)

    def test_library_map_uses_published_versions_and_retains_isolates(self):
        a, b = "Control System Foundations", "Measured Intervention Outcomes"
        body = f"Measured result.\n# References\n[1] Author. {b}. 2021.\n[2] Author. {b}. 2021."
        aid = self.publish("a", a, body)
        bid = self.publish("b", b, f"Measured result.\nReferences\n[1] {a}. 2020.")
        self.publish("isolate", "Resource Budget Estimates", f"Measured result. We compare with {a}.")
        self.stage("a", "Revised title awaits review", "This draft removes the bibliography.")
        self.stage("new", b, "Another draft with a duplicate title.")
        library.put(self.db, "note", "note", b, body, sha256(body.encode()).hexdigest())

        graph = paper_lineage.library_lineage(self.db)
        self.assertEqual(graph["total_papers"], 3)
        self.assertEqual([p["source_id"] for p in graph["papers"]], ["a", "b", "isolate"])
        self.assertEqual(graph["papers"][0]["digest"], aid)
        self.assertEqual(graph["papers"][0]["title"], a)
        self.assertEqual(graph["total_citations"], 2)
        self.assertEqual(graph["citations"], [{"source_id": "a", "target_id": "b"},
                                               {"source_id": "b", "target_id": "a"}])
        pins = dict(source_id="a", digest=aid, target_id="b", target_digest=bid)
        edge = paper_lineage.library_lineage(self.db, **pins)["citation"]
        self.assertEqual({key: edge[key] for key in pins}, pins)
        self.assertEqual(edge["quote"], body[edge["start"]:edge["end"]])
        with self.assertRaisesRegex(ValueError, "source_id, digest, target_id and target_digest"):
            paper_lineage.library_lineage(self.db, source_id="a")
        with self.assertRaisesRegex(ValueError, "直接引用"):
            paper_lineage.library_lineage(self.db, **{**pins, "source_id": "b", "digest": bid})

        self.publish("b", "Adjusted Measured Intervention Outcomes", "Measured result. Corrected version.")
        with self.assertRaisesRegex(ValueError, "发布版本"):
            paper_lineage.library_lineage(self.db, **pins)
        self.assertEqual(paper_lineage.library_lineage(self.db)["citations"], [])

    def test_library_map_reads_empty_library_without_creating_it(self):
        self.assertEqual(paper_lineage.library_lineage(self.db),
                         {"papers": [], "citations": [], "total_papers": 0, "total_citations": 0})
        self.assertFalse(Path(self.db).exists())

    def test_project_map_uses_selected_historical_references_and_excludes_outside_papers(self):
        a, b = "Control System Foundations", "Measured Intervention Outcomes"
        aid = self.publish("a", a, "Measured result.")
        raw = f"Measured result.\nReferences\n[1] Author. {a}. 2018."
        old = self.publish("b", b, raw)
        self.publish("c", "Outside Citation Example", f"Measured result.\nReferences\n[1] {a}.")
        project = {"project_id": "demo"}
        ccfa_builtin.dispatch(self.db, "ccfa_project", {**project, "title": "Demo"})
        for sid, digest in (("a", aid), ("b", old)):
            rev = workspace.dispatch(self.db, "project_materials", project)["revision"]
            workspace.dispatch(self.db, "project_link", {**project, "revision": rev, "source_id": sid, "digest": digest})
        new = self.publish("b", b, "Measured result.\nReferences removed in this revision.")
        data = paper_lineage.lineage(self.db, project_id="demo")
        self.assertEqual(data["total_papers"], 2)
        edge, = data["citations"]
        self.assertEqual((edge["source_id"], edge["target_id"], edge["digest"]), ("b", "a", old))
        passage = library.read_source(self.db, "b", digest=old, offset=edge["start"], limit=len(edge["quote"]))
        self.assertEqual(passage["content"], edge["quote"])
        self.assertEqual(paper_lineage.lineage(self.db, "b", old)["citations"], [edge])
        self.assertEqual(paper_lineage.lineage(self.db, "b", new)["citations"], [])
        with self.assertRaisesRegex(ValueError, "unavailable"):
            paper_lineage.lineage(self.db, "b", "0" * 64)

    def test_map_rejects_stale_reference_offsets_and_unlinked_mentions(self):
        self.stage("a", "Control System Foundations", "Material.")
        self.stage("b", "Measured Intervention Outcomes", "References\n[1] Control System Foundations.")
        with library._connection(self.db, write=True) as conn:
            conn.execute("UPDATE source_references SET start=start+1,end=end+1 WHERE source_id='b'")
        self.assertEqual(paper_lineage.lineage(self.db, "b")["citations"], [])

    def test_missing_longer_title_does_not_create_a_direct_citation_to_the_shorter_paper(self):
        title = "Learning Reliable Robot Skills"
        self.publish("short", title, "Measured result.")
        for sid, cited in (("extension", title + " Under Sensor Noise"),
                           ("subtitle", title + ": Lessons from Deployment"),
                           ("long_emphasis", "_" + title + " Under Sensor Noise_ , SIPC, 2024."),
                           ("mixed_emphasis", "_" + title + "_ Under Sensor Noise, SIPC, 2024."),
                           ("suffix", "A Reassessment of " + title)):
            self.publish(sid, "Experiments " + sid, f"Measured result.\nReferences\n[1] Zhang. {cited}. 2024.")
            self.assertEqual(paper_lineage.lineage(self.db, sid)["citations"], [])
            self.assertEqual(paper_relations.relations(self.db, sid)["upstream"], [])
        for sid, cited in (("plain", title + ". 2024."),
                           ("venue", title + ", in Proceedings of the Robotics Conference."),
                           ("acronym", title + ", SIPC, 2024."),
                           ("italic", "_" + title + "_ , Symposium on Small Robots, 2024."),
                           ("bold", "**" + title + "** , Journals of Robotic Science, 2024."),
                           ("quoted", "“" + title + ",” Journal of Engineering.")):
            self.publish(sid, "Validation " + sid, f"Measured result.\nReferences\n[1] Zhang. {cited}")
            edge, = paper_lineage.lineage(self.db, sid)["citations"]
            self.assertEqual(edge["target_id"], "short")
            self.assertIn(cited, edge["quote"])
        self.publish("long", title + " Under Sensor Noise", "Measured result.")
        edge, = paper_lineage.lineage(self.db, "extension")["citations"]
        self.assertEqual(edge["target_id"], "long")
        self.publish("other", "Modular System Studies", "Measured result.")
        merged = f"Zhang. {title}. 2024.\nKlein. A Survey of Modular System Studies. 2023."
        self.publish("merged", "Evidence from Multiple Labs", "Measured result.\nReferences\n[1] " + merged)
        self.assertEqual(paper_lineage.lineage(self.db, "merged")["citations"], [])

    def test_map_preserves_unicode_page_anchors(self):
        title = "Control System Foundations"
        self.stage("a", title, "Material.")
        raw = "🧪 First page.\nReferences\n[1] Control System Foundations."
        boundary = raw.index("References")
        library.put(self.db, "b", "paper", "Measured Intervention Outcomes", raw, sha256(raw.encode()).hexdigest(),
                    file_info={"path_key": str(Path(self.db).with_name("fixture.pdf")), "stamp": "test"},
                    page_ranges=[dict(page=1, start=0, end=boundary), dict(page=2, start=boundary, end=len(raw))])
        edge, = paper_lineage.lineage(self.db, "a")["citations"]
        self.assertEqual(edge["page"], 2)
        self.assertEqual(raw[edge["start"]:edge["end"]], edge["quote"])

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
