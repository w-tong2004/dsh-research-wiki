from hashlib import sha256
from pathlib import Path
import os
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from store import ccfa_builtin, knowledge, library, paper_dates, paper_lineage, paper_relations, workspace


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

    def test_timeline_dates_use_a_registered_identifier_or_consistent_reference_dates(self):
        a = "Prior Results on Temporal Ordering"
        b = "Conflicting Editions of an Analysis"
        self.publish("prior", a, "Measured result.")
        self.publish("conflict", b, "Measured result.")
        self.publish("arxiv-2509.12345v2", "Newer Study", f"Measured result.\nReferences\n[1] {a}. 2019.\n[2] {b}. 2022.")
        self.publish("arxiv-2519.12345", "Invalid Submission Month", f"Measured result.\nReferences\n[1] {b}. 2021.")
        self.publish("unknown", "Spring 2023 Award Recipients", "Measured result. arXiv:2510.12345 is related work.")
        self.publish("dated", "Reported Publication Date", "Published: 2002-02-28\nMeasured result.")
        self.publish("invalid", "Invalid Publication Month", "Published: 2002-02-30\nMeasured result.")
        with patch.object(paper_dates, "_zotero_dates", side_effect=AssertionError("unnecessary Zotero read")):
            graph = paper_lineage.library_lineage(self.db)
        dates = {p["source_id"]: (p["year"], p["month"], p["year_basis"]) for p in graph["papers"]}
        self.assertEqual(dates["arxiv-2509.12345v2"], (2025, 9, "arxiv_id"))
        self.assertEqual(dates["arxiv-2519.12345"], (None, None, None))
        self.assertEqual(dates["prior"], (2019, None, "bibliography"))
        self.assertEqual(dates["conflict"], (None, None, None))
        self.assertEqual(dates["unknown"], (None, None, None))
        self.assertEqual(dates["dated"], (2002, 2, "paper"))
        self.assertEqual(dates["invalid"], (2002, None, "paper"))

    def test_timeline_zotero_dates_require_a_matching_undeleted_personal_item(self):
        db = Path(self.db).with_name("zotero.sqlite")
        backup = db.with_suffix(".sqlite.bak")
        with sqlite3.connect(db) as conn:
            conn.executescript("""
                CREATE TABLE libraries(libraryID INTEGER, type TEXT);
                CREATE TABLE items(itemID INTEGER, libraryID INTEGER, key TEXT);
                CREATE TABLE itemData(itemID INTEGER,fieldID INTEGER,valueID INTEGER);
                CREATE TABLE fields(fieldID INTEGER,fieldName TEXT);
                CREATE TABLE itemDataValues(valueID INTEGER,value TEXT);
                CREATE TABLE deletedItems(itemID INTEGER);
                INSERT INTO libraries VALUES(1,'user'),(2,'group');
                INSERT INTO fields VALUES(1,'title'),(2,'date'),(3,'url'),(4,'DOI');
            """)
            for i, (key, title, date, lid) in enumerate([
                ("AAAA1111", "The First Study", "2024-02-29 February 29, 2024", 1),
                ("BBBB2222", "A Different Work", "2020-00-00 2020", 1),
                ("CCCC3333", "Dates Without Months", "2023-00-00 2023", 1),
                ("DDDD4444", "Deleted Paper", "2019-01-01", 1),
                ("EEEE5555", "Group Paper", "2022-03-01", 2),
                ("FFFF6666", "Invalid Date", "2023-02-29", 1),
            ], 1):
                conn.execute("INSERT INTO items VALUES(?,?,?)", (i, lid, key))
                conn.executemany("INSERT INTO itemData VALUES(?,?,?)", [(i, 1, 2*i), (i, 2, 2*i+1)])
                conn.executemany("INSERT INTO itemDataValues VALUES(?,?)", [(2*i, title), (2*i+1, date)])
                self.publish("zotero-user-" + key, title if i != 2 else "An Unrelated Renamed Item", "Measured result.")
            conn.execute("INSERT INTO deletedItems VALUES(4)")
            conn.executemany("INSERT INTO itemDataValues VALUES(?,?)", [
                (101, "https://arxiv.org/abs/2403.12345v3"),
                (102, "10.48550/arXiv.2403.12345"),
            ])
            conn.executemany("INSERT INTO itemData VALUES(?,?,?)", [(3, 3, 101), (3, 4, 102)])
        conn.close()
        with patch.dict(os.environ, {"DSH_RESEARCH_WIKI_ZOTERO_DB": str(db)}):
            result = {p["source_id"][-8:]: p for p in paper_lineage.library_lineage(self.db)["papers"]}
            self.assertEqual((result["AAAA1111"]["year"], result["AAAA1111"]["month"],
                              result["AAAA1111"]["year_basis"]), (2024, 2, "zotero"))
            self.assertEqual((result["CCCC3333"]["year"], result["CCCC3333"]["month"],
                              result["CCCC3333"]["year_basis"]), (2024, 3, "arxiv_id"))
            for key in ("BBBB2222", "DDDD4444", "EEEE5555", "FFFF6666"):
                self.assertIsNone(result[key]["year"])
            backup.write_bytes(db.read_bytes())
            locked = sqlite3.connect(db)
            self.addCleanup(locked.close)
            locked.execute("BEGIN EXCLUSIVE")
            graph = paper_lineage.library_lineage(self.db)
            self.assertEqual(graph["papers"][0]["year_basis"], "zotero_backup")
            self.assertFalse(Path(str(backup) + "-wal").exists())
            self.assertFalse(Path(str(backup) + "-shm").exists())
            Path(str(backup) + "-journal").write_bytes(b"backup in progress")
            self.assertIsNone(paper_lineage.library_lineage(self.db)["papers"][0]["year"])
            locked.rollback()
            with locked:
                locked.execute("INSERT INTO deletedItems VALUES(1)")
            self.assertIsNone(paper_lineage.library_lineage(self.db)["papers"][0]["year"])

    def test_timeline_uses_only_the_article_own_canonical_identifiers(self):
        year = "2026-04-23"
        neurips = "https://proceedings.neurips.cc/paper_files/paper/2025/hash/" + "a" * 32 + "-Abstract-Conference.html"
        cases = [
            (year, neurips, "", (2025, None, "proceedings")),
            ("2025-12-04", neurips, "", (2025, 12, "zotero")),
            (None, "https://aclanthology.org/2024.acl-long.24/", "10.18653/v1/2024.acl-long.24", (2024, None, "proceedings")),
            (year, "https://ieeexplore.ieee.org/abstract/document/12345678", "10.1109/ICRA54321.2024.12345678", (2024, None, "proceedings")),
            (year, "https://ieeexplore.ieee.org/abstract/document/123", "10.1109/ICRA54321.2024.12345678", (2026, 4, "zotero")),
            (year, "https://proceedings.mlr.press/v267/example25a.html", "", (2026, 4, "zotero")),
            (year, "https://arxiv.org/pdf/2602.12345v2.pdf", "", (2026, 2, "arxiv_id")),
            (year, "https://arxiv.org/html/2610.12345", "", (2026, 10, "arxiv_id")),
            (None, "", "10.48550/arXiv.2308.12345", (2023, 8, "arxiv_id")),
            (year, "https://arxiv.org/abs/2503.12345", "10.48550/arxiv.2503.54321", (2026, 4, "zotero")),
            (year, "https://arxiv.org.example.com/abs/2308.12345", "", (2026, 4, "zotero")),
            (year, "https://arxiv.org/abs/2614.12345", "", (2026, 4, "zotero")),
            (year, "https://arxiv.org/search/?query=2308.12345", "", (2026, 4, "zotero")),
        ]
        for date, url, doi, expected in cases:
            with self.subTest(url=url, doi=doi):
                self.assertEqual(paper_dates._record_date(date, url, doi, "zotero"), expected)
        preprint = "PDF: https://arxiv.org/pdf/2211.09935"
        self.assertEqual(paper_dates._record_date(year, neurips, "", "zotero", "Venue: 2025\n" + preprint),
                         (2022, 11, "arxiv_id"))
        for notes in ("Related " + preprint, preprint + " with errata", "Cites https://arxiv.org/pdf/2211.09935",
                      preprint + "\nPDF: https://arxiv.org/pdf/2401.12345"):
            self.assertEqual(paper_dates._record_date(year, neurips, "", "zotero", notes), (2025, None, "proceedings"))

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
