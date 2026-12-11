"""Setup regressions covering read-only planning, independent targets and corrupt environments."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys

SETUP = Path(__file__).resolve().parents[3] / "완성품/환경 구성"
sys.path.insert(0, str(SETUP))
from profile_install import check_target, inspect_env, install_gpu


class ProfileInstallTests(unittest.TestCase):
    def test_refuse_to_touch_existing_personal_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            target = base / "기존 폴더"
            target.mkdir()
            marker = target / "keep.txt"
            marker.write_bytes(b"unchanged")
            with patch("profile_assets.prepare", side_effect=AssertionError), self.assertRaises(ValueError):
                install_gpu("amd-asr",base,[],target,True,None,acquire=True)
            self.assertEqual(marker.read_bytes(), b"unchanged")

    def test_reject_nested_env_or_managed_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            for subdir in ("검증용 부품/새 환경","데이터/nested"):
                with self.subTest(subdir=subdir), self.assertRaises(ValueError):
                    check_target(base,base/subdir)
            other = base / "existing"
            other.mkdir()
            (other/"pyvenv.cfg").touch()
            with self.assertRaises(ValueError):
                check_target(base,other/"new-env")

    def test_damaged_venv_does_not_block_status_of_other_profiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root/"Scripts").mkdir()
            (root/"Scripts/python.exe").touch()
            (root/"pyvenv.cfg").write_bytes(bytes([255]))
            info = inspect_env("nvidia-cuda",root)
            self.assertFalse(info["configured"])
            self.assertEqual(info["issues"][0]["problem"],"UNREADABLE_VENV_CONFIG")

            (root/"pyvenv.cfg").write_text("version = 3.13.13", encoding="utf-8")
            distribution = root / "Lib/site-packages/example-1.0.dist-info"
            distribution.mkdir(parents=True)
            (distribution/"METADATA").write_bytes(bytes([255]))
            info = inspect_env("nvidia-cuda",root)
            self.assertIn("UNREADABLE_PACKAGE_METADATA", {issue["problem"] for issue in info["issues"]})
            self.assertFalse(info["configured"])
