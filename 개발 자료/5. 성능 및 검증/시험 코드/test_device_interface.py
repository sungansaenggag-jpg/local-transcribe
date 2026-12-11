"""Keep the UI gate and compact execution reports faithful to the common CLI."""
from contextlib import nullcontext
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from device_ui import DeviceUI
from workspace_view import execution_info


class DeviceInterfaceTests(TestCase):
    def setUp(self):
        self.ui = DeviceUI.__new__(DeviceUI)
        self.ui.inventory = {"hardware":{"adapters":[{"vendor":"AMD","name":"AMD test card"}]},
                             "profiles":{"amd-asr":{"metadata_matches":True, "models":{}},
                                         "amd-stages":{"metadata_matches":True, "models":{}}}}

    def test_installed_gpu_requires_model_specific_inference(self):
        request = {"model":"turbo","device":"amd-rocm"}
        self.assertIn("실제 추론",self.ui.validate(request))
        self.ui.inventory["profiles"]["amd-asr"]["models"]["turbo"] = {"state":"passed_cached_inference"}
        self.assertIsNone(self.ui.validate(request))
        self.assertIn("품질",self.ui.validate(request | {"model":"large-v3"}))
        self.assertIn("장치",self.ui.validate(request | {"device":"nvidia-cuda"}))

    def test_optional_stage_does_not_require_amd_asr_environment(self):
        self.ui.inventory["profiles"].pop("amd-asr")
        self.assertIsNone(self.ui.validate(dict(model="large-v3", device="cpu", align="word", align_device="amd-rocm")))
        self.ui.inventory["profiles"]["amd-stages"]["metadata_matches"] = False
        self.assertIn("환경",self.ui.validate(dict(device="cpu",align="word",align_device="amd-rocm")))
        self.assertIsNone(self.ui.validate(dict(device="cpu",align="off",align_device="amd-rocm")))

    def test_historical_revision_device_report_omits_transcript(self):
        record = {"segments":[{"text":"private"}], "stage_execution":{"align":{
            "requested_device":"amd-rocm","actual_device":"cpu","cpu_fallback":True,
            "fallback_from":{"reason":"GPU_COMPONENT_MISSING","path":"private"}}}}
        with patch("workspace_view.job_folder", return_value=Path(".")), patch("workspace_view.locked",return_value=nullcontext()), \
             patch("workspace_view.existing",return_value={"job_id":"job","revision_id":"new"}), \
             patch("workspace_view.revision",return_value=record) as revision:
            reply = execution_info({"job_id":"job","revision_id":"old"})
            self.assertEqual(revision.call_args.args[1],"old")
            self.assertEqual(reply["stage_execution"]["align"]["fallback_reason"], "GPU_COMPONENT_MISSING")
            self.assertNotIn("private",str(reply))
            revision.return_value = {"segments":[]}
            self.assertEqual(execution_info({"job_id":"job"})["stage_execution"], {})
