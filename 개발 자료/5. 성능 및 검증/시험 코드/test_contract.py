import json
import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from runtime import FOLDERS, REQUIRED, Problem, file_issues, resolve, schema


class ContractTests(unittest.TestCase):
    def test_truncated_weight_detected_before_running(self):
        with tempfile.TemporaryDirectory() as tmp, patch("runtime.MODELS", Path(tmp)):
            folder = Path(tmp) / FOLDERS["turbo"]
            folder.mkdir()
            entries = []
            for name in REQUIRED:
                if name != "MODEL-SOURCE.json":
                    (folder / name).write_bytes(b"abc")
                    entries.append({"path": name, "size_bytes": 3,
                                    "sha256": hashlib.sha256(b"abc").hexdigest()})
            (folder / "MODEL-SOURCE.json").write_text(json.dumps({"files": entries}))
            self.assertEqual(file_issues("turbo"), [])
            (folder / "config.json").write_bytes(b"abd")
            self.assertEqual(file_issues("turbo"), [str(folder / "config.json")])
            (folder / "config.json").write_bytes(b"abc")
            (folder / "model.bin").write_bytes(b"a")
            self.assertEqual(file_issues("turbo"), [str(folder / "model.bin")])

    def test_nonfinite_numbers_return_a_json_error(self):
        for token in (b"NaN", b"1e500"):
            proc = subprocess.run([sys.executable, str(Path(__file__).resolve().parents[3] / "완성품/프로그램/cli.py"), "transcribe", "-"],
                                  input=b'{"settings":{"vad_onset":' + token + b'}}', capture_output=True)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(json.loads(proc.stdout)["error"]["code"], "INVALID_INPUT")

    def test_fixed_and_selectable(self):
        self.assertFalse(schema()["batch_size"]["editable"])
        self.assertEqual(resolve({"model": "large-v3", "export": []})["export"], [])
        self.assertEqual(resolve({})["language"], "ko")

    def test_invalid(self):
        for request in ({"batch_size": 2}, {"batch_size": True}, {"unknown": 1},
                        {"export": ["md", "md"]}, {"model": "../../../bad"}):
            with self.subTest(request=request), self.assertRaises(Problem):
                resolve(request)
