"""Opt-in, offline end-to-end checks with the installed multilingual model."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import worker


@unittest.skipUnless(os.environ.get("DSH_WIKI_TEST_EMBEDDINGS") == "1", "requires the prepared local embedding runtime")
class MultilingualPaperDiscovery(unittest.TestCase):
    def test_long_cjk_passages_cover_original_text_without_tokenizer_truncation(self):
        from store import embedding, search_index, semantic
        encoder = embedding.get_encoder()
        body = "漢！" * 950
        with TemporaryDirectory() as folder:
            db = str(Path(folder) / "cjk.sqlite3")
            worker.import_source(db, {"source_id": "cjk", "kind": "paper", "content": body})
            self.assertTrue(semantic.build_index(db, encoder=encoder)["complete"])
            with search_index.connection(db) as conn:
                spans = conn.execute("SELECT start,end FROM chunks WHERE target='passage' ORDER BY start").fetchall()
            self.assertGreater(len(spans), 1)
            end = 0
            for i, (start, stop) in enumerate(spans):
                if i:
                    self.assertLess(start, end)
                else:
                    self.assertEqual(start, 0)
                self.assertGreater(stop, end)
                self.assertFalse(encoder.tokenizer.encode(body[start:stop]).overflowing)
                end = stop
            self.assertEqual(end, len(body))

    def test_discover_papers_by_topic_in_a_mixed_language_library(self):
        papers = {
            "robot": ("Learning to recover",
                      "Robots retrieve past failed manipulation episodes to choose a corrective action after making a mistake."),
            "battery": ("Power saving in wireless sensor networks",
                        "Wireless sensors switch their radios off between transmissions to extend the battery life of remote monitoring devices."),
            "flood": ("River discharge forecasts",
                      "To forecast floods, this study combines upstream streamflow and rainfall to predict when a river will exceed its warning level."),
            "memory": ("Memory allocation for database servers",
                       "The allocator reserves contiguous blocks of RAM for an in-memory database to reduce fragmentation."),
            "radio": ("Measuring distant galaxies",
                      "Radio telescopes estimate the distance and velocity of galaxies using redshift measurements."),
            "finance": ("Household budgets",
                        "We measure how mortgage interest rates affect household savings and future spending."),
            "sales": ("有没有办法提升预测准确率？",
                      "本文介绍给电商销售额预测模型挑选超参数的方法，并汇总不同规格手机的销量。"),
            "ships": ("水下声源定位",
                      "声学传感器阵列接收海浪中的螺旋桨噪声，确定远处航行船只的位置。"),
        }
        questions = {
            "robot": "机器人走错一步以后，如何从自己以前犯过的错中找到补救办法？",
            "battery": "有没有办法让野外传感器少耗电，电池用得更久？",
            "flood": "暴雨来临时，怎样预判河水会不会超过警戒水位？",
            "ships": "哪篇文章研究用海里的声音找到船只？",
        }
        with TemporaryDirectory(prefix="research-wiki-discovery-") as folder:
            db = str(Path(folder) / "papers.sqlite3")
            def run(action, **args):
                return worker.dispatch({"db": db, "action": action, "args": args})
            for sid, (title, content) in papers.items():
                run("import", source_id=sid, kind="paper", title=title, content=content)
            run("import", source_id="chat", kind="chat", content=questions["robot"])
            while not run("build_index")["complete"]:
                pass
            for expected, query in questions.items():
                with self.subTest(expected=expected):
                    exact = run("search", query=query, include_raw=True)
                    self.assertFalse([r for r in exact["raw_hits"] if r["kind"] == "paper"])
                    result = run("discover", query=query, limit=3)
                    self.assertTrue(result["semantic_available"], result.get("detail"))
                    self.assertEqual(result["coverage"]["total_papers"], len(papers))
                    self.assertTrue(result["coverage"]["complete"])
                    found = result["papers"][0]
                    self.assertEqual(found["source_id"], expected, [r["title"] for r in result["papers"]])
                    self.assertIn("semantic", found["match"])
                    self.assertNotIn("chat", [r["source_id"] for r in result["papers"]])
                    self.assertIn(found["passage"], papers[expected][1] + " " + papers[expected][0])

if __name__ == "__main__":
    unittest.main()
