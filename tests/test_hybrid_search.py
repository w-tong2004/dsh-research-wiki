"""Versioned read-only retrieval contracts, using isolated data and a deterministic encoder."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import json
import sqlite3
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from store import cancellation, ccfa_builtin, embedding, experience, library, search_index, search_v1, semantic, workspace


class Encoder:
    dimension = 3
    model_id = "test-encoder/1"

    def __init__(self, model=None, during_encode=None):
        self.model_id = model or self.model_id
        self.during_encode = during_encode
        self.calls = []

    def encode_passages(self, texts):
        self.calls.extend(texts)
        if self.during_encode:
            callback, self.during_encode = self.during_encode, None
            callback()
        return self.encode_queries(texts)

    def encode_queries(self, texts):
        vectors = []
        for text in texts:
            text = text.lower()
            if "quasar" in text and "sodium" in text:
                vectors.append([1.,1.,0.])
            elif "quasar" in text or "天体" in text:
                vectors.append([1., 0., 0.])
            elif "sodium" in text or "电池" in text:
                vectors.append([0., 1., 0.])
            else:
                vectors.append([0., 0., 1.])
        return vectors


class SearchTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = str(Path(folder.name)/"isolated.sqlite3")
        self.encoder = Encoder()

    def put(self, sid, text, *, kind="paper", title=None, ranges=None, old=None):
        digest = sha256(text.encode()).hexdigest()
        registration = {"path_key": self.db + sid + ".pdf", "stamp": digest} if ranges else None
        library.put(self.db, sid, kind, title or sid, text, digest, file_info=registration,
                    expected_digest=old, page_ranges=ranges)
        return digest

    def build(self, *, size=32, encoder=None, rebuild=False, **kwargs):
        for i in range(300):
            out = search_v1.build_index(self.db, encoder=encoder or self.encoder, batch_size=size,
                                        rebuild=rebuild and i == 0, **kwargs)
            self.assertLessEqual(out["indexed_this_call"], size)
            if out["complete"]:
                return out
        self.fail("Index did not converge")

    def search(self, query, **kwargs):
        return search_v1.search(self.db, query, encoder=self.encoder, **kwargs)

    def test_only_requested_section_and_children_can_supply_originals(self):
        body = ("1 Introduction\nThe performance terms occur in the introduction.\n"
                "3 Methods\nThe design reads a small routing table.\n"
                "3.1 Selection\nThe delayed commit rule uses a distinct signal.\n"
                "3.2 Validation\nThe verifier checks an independent signal after retrieval.\n"
                "4 Results\nPerformance improved across trials. See Section 3.")
        self.put("a", body, title="AlphaProbe: Controlled Paper")
        for indexed in (False, True):
            if indexed:
                self.build()
            hits = self.search("AlphaProbe 第三章的 performance", scope="paper")["hits"]
            self.assertTrue(hits)
            self.assertTrue(any("delayed commit" in h["evidence_quote"] for h in hits))
            self.assertTrue(all(body.index("3 Methods") <= h["evidence_start"] < h["evidence_end"] <= body.index("4 Results") for h in hits))
            subsection = self.search("Section 3.1 performance", source_id="a")["hits"]
            self.assertTrue(subsection)
            self.assertTrue(all(body.index("3.1 Selection") <= h["evidence_start"] < h["evidence_end"] <= body.index("3.2 Validation") for h in subsection))
            self.assertFalse(self.search("AlphaProbe Section 99 performance", scope="paper")["hits"])

    def test_named_paper_outside_the_project_does_not_become_a_citing_paper_hit(self):
        self.put("a", "Performance measurement of the system.", title="AlphaProbe: Controlled Paper")
        bid = self.put("b", "We compare our performance to AlphaProbe.", title="BetaTool: Other Paper")
        project = {"project_id": "topic"}
        ccfa_builtin.dispatch(self.db, "ccfa_project", {**project,"title":"Study of AlphaProbe"})
        revision = workspace.dispatch(self.db,"project_materials",project)["revision"]
        workspace.dispatch(self.db,"project_link",{**project,"source_id":"b","digest":bid,"revision":revision})
        for indexed in (False, True):
            if indexed:
                self.build()
            result = self.search("AlphaProbe performance", topic_id="topic")
            self.assertEqual(result["hits"], [])
            self.assertIn("未选入",result["detail"])
            self.assertTrue(self.search("BetaTool performance",topic_id="topic")["hits"])

    def test_reader_and_project_search_pinned_text_cards_and_pages(self):
        old_text = "1 Intro\nInitial evidence.\n3 Measurements\nThe old amber result."
        sid = "probe"
        cut = old_text.index("3 Measurements")
        old = self.put(sid, old_text, title="AlphaProbe: Original", ranges=[
            {"page":2,"start":0,"end":cut},{"page":5,"start":cut,"end":len(old_text)}])
        def publish(text, digest, quote, claim):
            part = library.read_source(self.db,sid,digest=digest)
            library.checkpoint(self.db,sid,digest,0,len(text),part["receipt"],"Measurement",[
                {"problem":"Results","method":"Measurement","claim":claim,"evidence":quote}])
            library.finalize(self.db,sid,digest)
        publish(old_text,old,"The old amber result.","Ancient analysis")
        proj = ccfa_builtin.dispatch(self.db,"ccfa_project",{"project_id":"lab","title":"Study"})
        workspace.dispatch(self.db,"project_link",{"project_id":"lab","revision":proj["revision"],
                                                 "source_id":sid,"digest":old})
        fresh_text = "1 Introduction\nThe new indigo observation."
        fresh = self.put(sid,fresh_text,title="FreshProbe: Revision",old=old,
                         ranges=[{"page":1,"start":0,"end":len(fresh_text)}])
        candidate = self.search("indigo",source_id=sid,digest=fresh,mode="exact")["hits"][0]
        self.assertEqual(candidate["digest"],fresh)
        self.assertFalse(self.search("amber",source_id=sid,digest=fresh,mode="exact")["hits"])
        publish(fresh_text,fresh,"The new indigo observation.","Recent analysis")
        self.build()
        for select in ({"topic_id":"lab"},{"source_id":sid,"digest":old}):
            for mode in ("exact","keyword","hybrid"):
                out = self.search("amber",mode=mode,scope="paper",**select)
                self.assertTrue(out["hits"])
                self.assertTrue(all((r["title"],r["digest"],r["evidence_page"])==("AlphaProbe: Original",old,5)
                                    for r in out["hits"]))
                self.assertFalse(self.search("indigo",mode=mode,scope="paper",**select)["hits"])
                if mode=="hybrid":
                    self.assertIn("未包含在当前语义索引",out["detail"])
                    self.assertFalse(out["semantic_available"])
            card = self.search("Ancient analysis",mode="exact",**select)["hits"][0]
            self.assertEqual((card["target_kind"],card["evidence_quote"]),("entry","The old amber result."))
            read = library.read_source(self.db,sid,card["evidence_start"],len(card["evidence_quote"]),card["digest"])
            self.assertEqual(read["content"],card["evidence_quote"])
        self.assertFalse(self.search("indigo",source_id=sid,digest=fresh,topic_id="lab")["hits"])
        self.assertFalse(self.search("indigo",source_id=sid,digest="0"*64)["hits"])
        self.assertTrue(self.search("indigo",mode="exact",source_id=sid)["hits"])
        with self.assertRaisesRegex(ValueError,"source_id"):
            self.search("amber",digest=old)
        other = self.put("modern","A current amber sample.")
        materials = workspace.dispatch(self.db,"project_materials",{"project_id":"lab"})
        workspace.dispatch(self.db,"project_link",{"project_id":"lab","revision":materials["revision"],
                                                 "source_id":"modern","digest":other})
        self.build()
        mixed = self.search("amber",topic_id="lab",scope="paper")
        self.assertTrue(mixed["semantic_available"])
        self.assertEqual({(r["source_id"],r["digest"]) for r in mixed["hits"]},{(sid,old),("modern",other)})

    def test_section_lists_ranges_and_partial_coverage(self):
        body = "\n".join(f"{i} Heading\nUnique content of section {i} is present." for i in range(1,7))
        self.put("a", body, title="AlphaProbe: Controlled Paper")
        intervals = {i:(body.index(f"{i} Heading"), body.index(f"{i+1} Heading") if i < 6 else len(body)) for i in range(1,7)}
        for indexed in (False, True):
            if indexed:
                self.build()
            for query, expected in [("第3节和第4节", {3,4}), ("sections 3 and 4", {3,4}), ("sections 2 and 5", {2,5}),
                                    ("第3节至第5节", {3,4,5}), ("sections 3 through 5", {3,4,5}),
                                    ("sections 3 and 8", {3})]:
                result = self.search(query, source_id="a")
                quotes = [row["evidence_quote"] for row in result["hits"]]
                for i in expected:
                    self.assertTrue(any(f"Unique content of section {i}" in q for q in quotes), query)
                for h in result["hits"]:
                    touched = {i for i,(a,b) in intervals.items() if max(a,h["evidence_start"]) < min(b,h["evidence_end"])}
                    self.assertLessEqual(touched, expected)
                if "8" in query:
                    self.assertIn("未找到第 8 节",result["detail"])

    def test_empty_and_missing_index_read_is_side_effect_free(self):
        self.assertEqual(self.search("w")["hits"], [])
        self.assertFalse(Path(self.db).exists())
        self.put("one", "Version X-37 is used.")
        with patch.object(embedding, "get_encoder", side_effect=AssertionError("query loaded model")):
            answer = search_v1.search(self.db, "X-37", mode="exact")
            self.assertEqual(answer["hits"][0]["evidence_start"], 0)
            self.assertEqual(answer["channels"], ["keyword"])
            self.assertTrue(semantic.discover(self.db, "X-37", build=True)["papers"])
        self.assertFalse(search_index.index_path(self.db).exists())

    def test_page_anchors_cross_language_subsets_and_direct_exact_mode(self):
        document = "Intro segment. A quasar with ID-Q731 observed."
        start = document.index("A quasar")
        self.put("science", document, ranges=[{"page": 1, "start": 0, "end": start},
                                              {"page": 7, "start": start, "end": len(document)}])
        self.put("battery", "Sodium can store energy.")
        self.put("note", "quasar discussion", kind="note")
        self.build(size=1)
        hits = self.search("天体", scope="paper")["hits"]
        self.assertEqual({h["source_id"] for h in hits}, {"science"})
        hit = hits[0]
        self.assertEqual(hit["evidence_page"], 7)
        self.assertEqual(document[hit["evidence_start"]:hit["evidence_end"]], hit["evidence_quote"])
        self.assertEqual(self.search("天体", scope="note")["hits"][0]["source_id"], "note")
        self.assertEqual(self.search("id-q731", mode="exact")["hits"], [])
        self.assertTrue(self.search("ID-Q731", mode="exact")["hits"])

    def test_partial_index_and_alternate_model_do_not_leak_generations(self):
        self.put("a", "quasar")
        self.put("b", "Sodium")
        first = search_v1.build_index(self.db, encoder=self.encoder, batch_size=1)
        self.assertFalse(first["complete"])
        self.assertIsNone(first["active_generation"])
        self.assertFalse(self.search("天体")["semantic_available"])
        self.assertTrue(self.search("quasar", mode="keyword")["hits"])
        old = self.build()
        next_encoder = Encoder("test-encoder/2")
        newer = search_v1.build_index(self.db, encoder=next_encoder, batch_size=1)
        self.assertEqual(newer["active_generation"], old["generation"])
        self.assertFalse(search_v1.search(self.db, "天体", encoder=next_encoder)["semantic_available"])
        self.assertTrue(self.search("天体")["hits"])
        final = self.build(encoder=next_encoder)
        self.assertNotEqual(final["generation"], old["generation"])
        self.assertEqual(search_v1.rollback_index(self.db)["generation"], old["generation"])
        self.assertTrue(self.search("天体")["hits"])

    def test_incremental_updates_deletions_and_rollback_cannot_resurrect_stale_hits(self):
        old = self.put("paper", "quasar extinct-tag")
        self.put("other", "quasar unmodified")
        self.build()
        self.build(rebuild=True)
        self.put("paper", "sodium new-tag", old=old)
        self.assertNotIn("paper",[h["source_id"] for h in self.search("天体")["hits"]])
        self.assertTrue(self.search("new-tag", mode="exact")["hits"])
        rollback = search_v1.rollback_index(self.db)
        self.assertTrue(rollback["requires_catch_up"])
        self.assertEqual(rollback["mode"],"keyword-only")
        self.assertFalse(self.search("天体")["hits"])
        self.assertFalse(self.search("quasar")["semantic_available"])
        self.assertTrue(self.search("quasar")["hits"])
        self.build(size=1)
        self.assertTrue(self.search("电池")["hits"])
        library.remove(self.db, "paper")
        self.assertNotIn("paper",[h["source_id"] for h in self.search("sodium")["hits"]])

    def test_missing_sidecar_cannot_rollback_and_remains_uncreated(self):
        self.put("paper","raw data")
        with self.assertRaisesRegex(ValueError,"No previous search generation"):
            search_v1.rollback_index(self.db)
        self.assertFalse(search_index.index_path(self.db).exists())

    def test_stale_encoding_during_update_is_dropped(self):
        old = self.put("paper", "quasar")
        enc = Encoder(during_encode=lambda: self.put("paper", "sodium", old=old))
        first = search_v1.build_index(self.db, encoder=enc)
        self.assertEqual(first["indexed_this_call"], 0)
        self.assertFalse(first["complete"])
        self.build()
        self.assertFalse(self.search("天体")["hits"])

    def test_competing_builders_publish_once_without_duplicate_chunks(self):
        self.put("long", "quasar material " * 900)
        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(self.build, size=1, encoder=Encoder()) for _ in range(2)]
            answers = [f.result(20) for f in futures]
        self.assertEqual(len({a["generation"] for a in answers}), 1)
        self.assertTrue(search_v1.index_status(self.db)["complete"])
        self.assertTrue(self.search("天体")["hits"])

    def test_two_client_processes_can_resume_and_publish_the_same_sidecar(self):
        self.put("z", "sodium on page. " * 2200)
        code = (
            "import sys\n"
            "from store import search_index\n"
            "from tests.test_hybrid_search import Encoder\n"
            "for _ in range(100):\n"
            " result = search_index.build_index(sys.argv[1], encoder=Encoder(), batch_size=2)\n"
            " if result['complete']:\n"
            "  print(result['generation'])\n"
            "  break\n"
            "else: raise RuntimeError('build did not finish')"
        )
        def launch():
            return subprocess.check_output([sys.executable, "-c", code, self.db], timeout=45,
                                           cwd=Path(__file__).resolve().parents[1], text=True).strip()
        with ThreadPoolExecutor(2) as pool:
            handles = [pool.submit(launch) for _ in range(2)]
            generation_a, generation_b = (handle.result(50) for handle in handles)
        self.assertEqual(generation_a, generation_b)
        with search_index.connection(self.db) as side:
            self.assertEqual(side.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertTrue(self.search("电池")["hits"])

    def test_note_legacy_exemplar_text_and_title_only_grounding_flags(self):
        self.put("old-writing", "An empirical narrative and framing.", kind="exemplar", title="A trade-off")
        self.put("old-chat", "A lab discussion on ReplicationID.", kind="chat")
        title = self.search("trade-off", scope="note", mode="exact")["hits"][0]
        self.assertEqual((title["kind"],title["source_kind"],title["target_kind"]), ("note","exemplar","title"))
        for field in ("evidence_start","evidence_end","evidence_quote","evidence_page"):
            self.assertIsNone(title[field])
        self.assertFalse(title["evidence_page_verified"])
        for word, expected in (("framing","old-writing"),("ReplicationID","old-chat")):
            row = self.search(word, scope="note", mode="exact")["hits"][0]
            self.assertEqual(row["source_id"], expected)
            self.assertIn(word,row["evidence_quote"])

    def test_cancellation_leaves_bounded_build_resumable(self):
        self.put("long", "sodium paragraph.\n" * 1000)
        before = search_v1.build_index(self.db, encoder=self.encoder, batch_size=1)
        def cancel():
            cancellation.bind(lambda: True)
        self.encoder.during_encode = cancel
        try:
            with self.assertRaises((sqlite3.OperationalError, InterruptedError)):
                search_v1.build_index(self.db, encoder=self.encoder, batch_size=2)
        finally:
            cancellation.bind(None)
        self.assertEqual(search_v1.index_status(self.db)["building"]["indexed_passages"], before["indexed_passages"])
        self.build()

    def test_unavailable_encoder_falls_back_to_anchored_lexical_results(self):
        self.put("a", "quasar")
        self.build()
        with patch.object(embedding, "get_encoder", side_effect=embedding.EmbeddingUnavailable("Offline")):
            result = search_v1.search(self.db, "quasar")
            self.assertTrue(result["hits"])
            self.assertEqual(result["detail"], "Offline")
            self.assertFalse(result["semantic_available"])
            self.assertFalse(search_v1.build_index(self.db)["available"])

    def test_only_grounded_active_success_cards_can_be_recalled(self):
        text = "A selected experiment. Tests passed."
        digest = self.put("trace", text, kind="note")
        with library._connection(self.db, write=True) as conn:
            experience.ensure_schema(conn)
            for ident, kind, status, quote in [("ok", "skill", "active", text), ("failed", "lesson", "active", text),
                                               ("replaced", "skill", "superseded", text), ("bad", "skill", "active", "wrong")]:
                body = json.dumps({"outcome":"success" if kind == "skill" else "failure", "steps":["safe-retry"]})
                conn.execute("""INSERT INTO agent_experiences(exp_id,exp_kind,title,trigger_or_error,body_json,source_id,
                    digest,evidence_start,evidence_end,evidence_quote,status,created_at,updated_at)
                    VALUES(?,?,?,'trigger',?,'trace',?,0,?,?,?,1,1)""",
                    (ident, kind, "quasar card", body, digest, len(quote), quote, status))
        for before_build in (True, False):
            if not before_build:
                self.build()
            hits = self.search("quasar" if before_build else "天体", scope="experience")["hits"]
            self.assertEqual([(h["ref_id"],h["kind"],h["uri"]) for h in hits], [("ok","experience","wiki://skill/ok")])
            self.assertEqual(hits[0]["evidence_quote"], text)
        policy = experience.dispatch(self.db,"experience_update",{"exp_id":"ok","revision":"1","failure_boundary":"sodium-only"})
        report = self.search("sodium-only",scope="experience",mode="exact")
        self.assertEqual(report["answer_status"],"not_assessed")
        updated = report["hits"][0]
        self.assertEqual(updated["failure_boundary"],"sodium-only")
        self.assertEqual(updated["evidence_quote"],text)
        self.assertFalse(search_v1.index_status(self.db)["complete"])
        self.build()
        dense = self.search("电池",scope="experience")["hits"]
        self.assertEqual(dense[0]["ref_id"],"ok")
        experience.dispatch(self.db,"experience_update",{"exp_id":"ok","revision":policy["revision"],"deactivate":True})
        self.assertFalse(self.search("sodium-only",scope="experience")["hits"])
        self.build()
        self.assertFalse(self.search("电池",scope="experience")["hits"])

    def test_warm_start_requires_model_digest_hash_text_and_unit_vector(self):
        text = "quasar"
        digest = self.put("p", text, title="Title")
        with library._connection(self.db, write=True) as conn:
            conn.execute("""CREATE TABLE bge_chunks(model TEXT,source_id TEXT,digest TEXT,
                text_hash TEXT,passage TEXT,vector BLOB)""")
            model = "test-encoder/1|dim=3|hybrid-v1"
            valid = struct.pack("<3f", 1., 0., 0.)
            for signature, raw, hashed, vec in [(model,"quasar","quasar",valid), (model,"Title","Title",b"invalid"),
                                                ("other","Title","Title",valid), (model,"wrong","Title",valid)]:
                conn.execute("INSERT INTO bge_chunks VALUES(?,?,?,?,?,?)",
                             (signature,"p",digest,sha256(hashed.encode()).hexdigest(),raw,vec))
        report = self.build()
        self.assertEqual((report["reused_vectors"],report["encoded_vectors"]), (1,1))
        self.assertEqual(self.encoder.calls, ["Title"])

    def test_rebuild_reuses_existing_side_vectors_without_copying_stale_metadata(self):
        self.put("x", "quasar")
        first = self.build()
        self.encoder.calls.clear()
        second = self.build(rebuild=True)
        self.assertNotEqual(first["generation"], second["generation"])
        self.assertEqual(self.encoder.calls, [])
        self.assertEqual(second["reused_vectors"], 2)

    def test_damaged_sidecar_and_corrupted_quotes_cannot_supply_false_evidence(self):
        self.put("x", "quasar")
        self.build()
        with search_index.connection(self.db, write=True) as conn:
            conn.execute("UPDATE chunks SET quote='fabricated quote' WHERE target='passage'")
        answer = self.search("天体")
        self.assertFalse(answer["hits"])
        with search_index.connection(self.db, write=True) as conn:
            conn.execute("PRAGMA user_version=999")
        answer = self.search("quasar")
        self.assertEqual(answer["channels"], ["keyword"])
        self.assertTrue(answer["hits"])
        self.assertIn("format", answer["detail"])

    def test_named_paper_focus_and_unrestricted_keyword_lookup(self):
        self.put("original", "quasar optics", title="OptiQ: Telescope Planning")
        self.put("application", "OptiQ was later used with sodium", title="Another Study")
        self.build()
        self.assertEqual({h["source_id"] for h in self.search("OptiQ 的方法是什么")["hits"]},{"original"})
        wider = self.search("OptiQ",mode="keyword")["hits"]
        self.assertIn("application", [h["source_id"] for h in wider])

    def test_exact_source_title_and_id_outrank_references_in_unrelated_text(self):
        name = "A concise method title"
        self.put("target-id", "Grounded body about different wording.", title=name)
        for i in range(9):
            self.put("earlier-"+str(i), "The paper "+name+" (target-id) was cited here.")
        for query in (name, "target-id"):
            hit = self.search(query, mode="exact", limit=1)["hits"][0]
            self.assertEqual((hit["source_id"],hit["target_kind"]),("target-id","title"))
            self.assertIsNone(hit["evidence_quote"])

    def test_notes_and_topic_filter_are_applied_before_the_limit(self):
        a = self.put("paper", "quasar")
        self.put("second", "quasar")
        self.put("note", "quasar", kind="note")
        with library._connection(self.db, write=True) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS workspace_project_sources(project_id TEXT,source_id TEXT,digest TEXT,
                PRIMARY KEY(project_id,source_id))""")
            from store import ccfa_builtin
            ccfa_builtin.ensure_schema(conn)
            conn.execute("INSERT INTO ccfa_projects VALUES('stars','Quasar study','[\"astronomy\"]','[]',1)")
            conn.execute("INSERT INTO workspace_project_sources(project_id,source_id,digest) VALUES('stars','paper',?)", (a,))
        self.assertEqual(self.search("astronomy",scope="topic")["hits"][0]["project_id"], "stars")
        matches = self.search("quasar",scope="paper",topic_id="stars",limit=1)["hits"]
        self.assertEqual([h["source_id"] for h in matches], ["paper"])
        self.assertEqual(self.search("quasar",scope="note",topic_id="stars")["hits"], [])


if __name__ == "__main__":
    unittest.main()
