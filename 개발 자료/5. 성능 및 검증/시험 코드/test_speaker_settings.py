import unittest
from runtime import Problem, resolve, schema


class SpeakerSettingsTests(unittest.TestCase):
    def test_independent_modes(self):
        for language in ("ko", "en", "ja"):
            for align in ("off", "word"):
                for speakers in ("off", "auto", 2):
                    request = dict(language=language, align=align, speakers=speakers)
                    self.assertEqual(resolve(request) | request, resolve(request))
        self.assertEqual(schema()["speakers"]["default"], "off")
        for invalid in (1, 2.0, True, "2", "guess"):
            with self.assertRaises(Problem):
                resolve({"speakers": invalid})
