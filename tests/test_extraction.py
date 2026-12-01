"""Verify that forgiving layout alignment still saves the exact, unique original quote."""
import unittest

from store.extraction import prepare_candidates


def finding(quote, claim="Improved retrieval"):
    return {"claim": claim, "evidence": quote}


class LayoutEvidenceTests(unittest.TestCase):
    def test_original_unicode_offsets_and_page_markers(self):
        raw = "🧪 Note. High-\nlighted efﬁciency\n\n[PDF 2]\nincreased 12%."
        offset = 331
        page = {"page": 2, "start": offset + raw.index("increased"), "end": offset + len(raw)}
        result = prepare_candidates(raw, offset, [page], [finding("Highlighted efficiency increased 12%.")])
        entry, = result["entries"]
        self.assertEqual(result["notes"], [])
        self.assertEqual(entry["evidence_start"], offset + raw.index("High-"))
        self.assertEqual(entry["evidence"], raw[raw.index("High-"):])

    def test_invalid_siblings_do_not_discard_a_valid_candidate(self):
        raw = "A  result. A\nresult. Unique finding. Partial ﬁ lost. Well-designed trial."
        result = prepare_candidates(raw, 0, [], [
            finding("A result."), finding("not present"), finding("Well designed trial."),
            finding("Unique finding.", "Success was 60%."), finding("Partial f"),
            {"method": []}, finding("Unique finding."),
        ])
        self.assertEqual(len(result["notes"]), 6)
        self.assertEqual([entry["evidence"] for entry in result["entries"]], ["Unique finding."])
        self.assertIn("多处", result["notes"][0])

    def test_only_parser_markers_can_be_hidden(self):
        self.assertFalse(prepare_candidates("Alpha\n[PDF 2]\nBeta", 0, [], [finding("Alpha Beta")])["entries"])

    def test_chinese_line_wrap_retains_the_exact_characters(self):
        result = prepare_candidates("搜\n索比对", 20, [], [finding("搜索比对")])
        self.assertEqual(result["entries"][0]["evidence"], "搜\n索比对")
        self.assertEqual(result["entries"][0]["evidence_start"], 20)


if __name__ == "__main__":
    unittest.main()
