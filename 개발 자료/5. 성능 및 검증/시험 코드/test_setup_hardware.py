import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


PATH = Path(__file__).resolve().parents[3] / "완성품/환경 구성/hardware_status.py"
SPEC = importlib.util.spec_from_file_location("setup_hardware", PATH)
hardware = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(hardware)


class HardwareInventoryTests(unittest.TestCase):
    def test_identical_model_adapters_keep_their_own_luid_memory_and_driver(self):
        desc = hardware.AdapterDesc1()
        desc.description = "example"
        desc.vendor = 0x1002
        desc.dedicated_video = 24 * 2**30
        desc.luid.low = 1
        first = hardware.adapter_record(desc, "one")
        desc.luid.low = 2
        second = hardware.adapter_record(desc, None)
        self.assertEqual(first["dedicated_vram_bytes"], 24 * 2**30)
        self.assertNotEqual(first["dxgi_luid"], second["dxgi_luid"])
        self.assertIsNone(second["driver_version"])
        desc.flags = 2
        self.assertIsNone(hardware.adapter_record(desc, None))

    def test_no_runtime_import_or_private_job_scan_in_default_inventory(self):
        with patch("subprocess.run", side_effect=AssertionError):
            for profile in ("cpu", "amd-asr", "amd-stages", "nvidia-cuda"):
                item = hardware.evidence(profile, Path("."), True)
                self.assertEqual(item["current_inference"], "unverified")
                self.assertEqual(item["current_quality"], "unverified")
                self.assertEqual(item["project_quality_reference"] is None, profile == "nvidia-cuda")

    def test_cached_inference_requires_matching_model_device_and_fingerprint(self):
        import compute
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".cuda-turbo-ready.json"
            card = dict(index=0, pci="0000:03:00.0", bytes=4096, name="fixture")
            entry = dict(signature="now", vendor="NVIDIA", model_folder=compute.FOLDERS["turbo"],
                         step="completed", segments=2, ready=True, actual="float16", device_index=0,
                         tested_at="test", devices=[card], backend="CTranslate2 CUDA")
            drivers = [{"vendor": "NVIDIA", "DriverVersion": "test"}]
            with patch.object(compute, "signature", return_value=("now", drivers)):
                for changes, expected in [({}, "passed_cached_inference"), ({"signature": "old"}, "stale"),
                                          ({"model_folder": compute.FOLDERS["large-v3"]}, "incomplete"),
                                          ({"segments": 0}, "incomplete"), ({"devices": [card, card]}, "incomplete")]:
                    with self.subTest(changes=changes):
                        path.write_text(json.dumps({"signature": "now", "result": entry | changes}), encoding="utf8")
                        result = hardware.cached_asr("nvidia-cuda", path.parent)
                        self.assertEqual(result["turbo"]["state"], expected)
                        self.assertEqual(result["large-v3"]["state"], "not_tested")
                path.write_text("broken", encoding="utf8")
                self.assertEqual(hardware.cached_asr("nvidia-cuda", path.parent)["turbo"]["state"], "unreadable")
