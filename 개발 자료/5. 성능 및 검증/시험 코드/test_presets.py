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

    def test_stage_devices_round_trip_and_cpu_override(self):
        with tempfile.TemporaryDirectory() as tmp, patch("presets.STORE",Path(tmp)/"presets.json"):
            item=save_preset(dict(name="GPU 조합",settings={"device":"amd-rocm","align":"word","align_device":"amd-rocm",
                                                       "speakers":2,"speakers_device":"cpu"}))
            ref={"name":item["name"],"version":item["version"]}
            self.assertEqual(select(ref)["settings"]["align_device"],"amd-rocm")
            result=transcribe(dict(input=str(DATA/"05-en_us.wav"),preset=ref,validate_only=True,
                                   settings={"device":"cpu","align_device":"cpu","speakers_device":"cpu"}))
            self.assertEqual(result["effective_settings"]["device"],"cpu")
            self.assertEqual(result["effective_settings"]["align_device"],"cpu")
            self.assertEqual(item["settings"]["device"],"amd-rocm")
