from unittest import TestCase

from store import reading_search as reading


def source(title, summary="", kind="paper"):
    return {"title": title, "summary": summary, "kind": kind}


class ReadingSearchTests(TestCase):
    def test_title_boundaries_attested_acronyms_and_discussion_scope(self):
        catalogue = {
            "main": source("Adaptive Sample Queue: A survey", "We introduce ASQ."),
            "memo": source("MEMO: Another study"),
            "fake": source("Automatic Split Quality", "A separate method."),
            "note": source("ASQ 与我的研究", kind="note"),
        }
        self.assertEqual(reading.source_mentions(catalogue, "Memory 如何工作", "all")[0], set())
        self.assertEqual(reading.source_mentions(catalogue, "ASQ 与我的研究有关吗", "all")[0], {"main", "note"})
        self.assertEqual(reading.source_mentions(catalogue, "ASQ 与我的研究有关吗", "paper")[0], {"main"})
        ids, question = reading.source_mentions(catalogue, "【Adaptive Sample Queue 表2】指标是什么意思", "all")
        self.assertEqual(ids, {"main"})
        plan = reading.ReadingQuestion.parse(question)
        self.assertEqual(plan.table, "2")
        self.assertTrue(plan.navigational())

    def test_original_paragraph_offsets_and_question_scope(self):
        body = "Paper heading\n\n" + ("Measurement details. " * 100) + "Different section."
        low, high = body.index("Measurement"), body.index("Different")
        spans = list(reading._paragraphs(body, low, high))
        self.assertTrue(all(low <= a < b <= high and b - a <= 840 for a, b in spans))
        self.assertEqual(" ".join(body[a:b] for a,b in spans), body[low:high].strip())
        self.assertEqual(reading.ReadingQuestion.parse("请解释第四章的结果").section, "4")
        self.assertFalse(reading.ReadingQuestion.parse("论文是怎么做的").directed())
