import unittest
from score import score


class ScoreTests(unittest.TestCase):
    def test_edit_types_and_normalization(self):
        self.assertEqual(score("카페, 11시.", "카페11시")["errors"], 0)
        result = score("가나다라", "가마라")
        self.assertEqual((result["substitutions"], result["deletions"], result["insertions"]), (1, 1, 0))
        self.assertEqual(score("가", "가나")["insertions"], 1)
