"""Acquisition checks use disposable paths and never require the network or a GPU."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

CONFIG = Path(__file__).resolve().parents[3] / "완성품/환경 구성"
sys.path.insert(0, str(CONFIG))
import profile_assets as assets
import prepare_amd


class ProfileAssetsTests(unittest.TestCase):
    def test_read_only_empty_plan_deduplicates_upstream_archive_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "absent"
            for profile in assets.MODES:
                planned = assets.plan(profile, base)
                downloads = planned["downloads"]
                self.assertEqual(planned["missing_download_bytes"], sum(x["size"] for x in downloads))
                self.assertEqual(len(downloads), len({x["sha256"] for x in downloads}))
                self.assertTrue(all(x["url"].startswith("https://") for x in downloads))
            self.assertFalse(base.exists())
            normal = assets.plan("amd-stages", base)
            own_python = assets.plan("amd-stages", base, include_python=False)
            self.assertEqual(normal["missing_download_bytes"] - own_python["missing_download_bytes"],
                             assets.python_row()["size"])

    def test_checked_archive_alias_is_accepted_without_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            base, seed = Path(tmp)/"base", Path(tmp)/"seed"
            seed.mkdir()
            data = b"wheel fixture"
            row = dict(file="canonical.whl", file_aliases=["alternate.whl"], path="wheels/canonical.whl",
                       size=len(data), sha256=hashlib.sha256(data).hexdigest(), url="https://example.invalid/a")
            alias = seed/row["file_aliases"][0]
            alias.write_bytes(data)
            folders = assets.folders(base, [seed])
            found = assets.obtain(base, folders, row, True, {})
            self.assertEqual(found, alias)
            self.assertEqual(prepare_amd.find(row, [found.parent]), alias)
            self.assertFalse(base.exists())

    def test_atomic_repair_preserves_damaged_file_on_bad_transfer(self):
        with tempfile.TemporaryDirectory() as tmp:
            base, seed = Path(tmp)/"base", Path(tmp)/"seed"
            target = base/"gpu-wheels"/"p.whl"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"old")
            valid = b"pack"
            row = dict(file="p.whl", path="gpu-wheels/p.whl", size=len(valid),
                       sha256=hashlib.sha256(valid).hexdigest(), url="https://example.invalid/a")
            with patch("configure.download", side_effect=lambda url,p: p.write_bytes(b"oops")):
                with self.assertRaises(ValueError):
                    assets.obtain(base, assets.folders(base, []), row, False, {})
            self.assertEqual(target.read_bytes(), b"old")
            seed.mkdir()
            (seed/row["file"]).write_bytes(valid)
            self.assertEqual(assets.obtain(base, assets.folders(base,[seed]), row, True, {}), target)
            self.assertEqual(target.read_bytes(), valid)
            self.assertEqual((seed/row["file"]).read_bytes(), valid)
