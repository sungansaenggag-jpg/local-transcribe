import unittest
from alignment_stage import align_segment, matching_units


class AlignmentTests(unittest.TestCase):
    def test_unknown_and_interpolated(self):
        words = [dict(word="말", start=.1, end=.2, score=0), dict(word="끝", start=.3, end=.4)]
        units = matching_units("말 123 끝", words, "ko", 500)
        self.assertEqual([u["time_source"] for u in units], ["aligned", "unknown", "possibly_interpolated"])
        self.assertIsNone(units[1]["start_ms"])

    def test_japanese_and_text_fallback(self):
        segment = dict(text="日本語。", id="s1", start_ms=0, end_ms=1000, time_source="asr_segment")
        row = dict(text="日本", words=[dict(word="日", start=.2, end=.3, score=.8)])
        out, = align_segment(segment, [row], "ja", 1000)
        self.assertEqual(out["text"], segment["text"])
        self.assertEqual(len(out["units"]), 4)
        self.assertEqual(out["time_source"], "asr_segment")
