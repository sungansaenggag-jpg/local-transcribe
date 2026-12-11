import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from presets import records,save_preset,select
from jobs import transcribe
from runtime import Problem
from verify_stage1 import DATA


class Presets(unittest.TestCase):
    def test_versions_reopen_and_one_job_override(self):
        with tempfile.TemporaryDirectory() as tmp, patch("presets.STORE",Path(tmp)/"presets.json"):
            item=save_preset(dict(name="낭독",settings={"language":"ja"}))
            save_preset(dict(name="낭독",settings={"language":"ko"}))
            ref={"name":"낭독","version":1}
            self.assertEqual(select(ref),item)
            job=transcribe(dict(input=str(DATA/"05-en_us.wav"),preset=ref,
                                settings={"language":"en"},validate_only=True))
            self.assertEqual(job["effective_settings"]["language"],"en")
            self.assertEqual(records()[0]["settings"]["language"],"ja")
            with self.assertRaises(Problem):
                save_preset(dict(name="오류",settings={"language":"xx"}))
