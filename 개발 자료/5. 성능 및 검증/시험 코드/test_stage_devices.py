import unittest
from unittest.mock import patch

import compute
from runtime import Problem, resolve, schema


class StageDevices(unittest.TestCase):
    def test_old_requests_remain_cpu_for_optional_stages(self):
        for asr in ("cpu", "amd-rocm"):
            settings = resolve({"device": asr, "align": "word", "speakers": 2})
            self.assertEqual(settings["align_device"], "cpu")
            self.assertEqual(settings["speakers_device"], "cpu")

    def test_stage_selection_is_independent_of_asr_and_precision(self):
        for align in ("cpu", "amd-rocm"):
            for speakers in ("cpu", "amd-rocm"):
                settings = resolve({"model": "large-v3", "align_device": align, "speakers_device": speakers})
                self.assertEqual(settings["compute_type"], "int8")
                self.assertEqual(settings["align_device"], align)
                self.assertEqual(settings["speakers_device"], speakers)
        with self.assertRaises(Problem):
            resolve({"speakers_device": "unknown-gpu"})
        self.assertEqual(schema()["align_device"]["stage"], "align")

    def test_cpu_optional_worker_does_not_inspect_gpu_environments(self):
        with patch("compute.required_card", side_effect=AssertionError), patch("compute.stage_environment", side_effect=AssertionError), patch("execution.run_child") as child:
            child.return_value.returncode = 0
            compute.launch(None, ["worker"], {"device": "amd-rocm"}, "align", None, None)
            child.assert_called_once()

    def test_optional_gpu_worker_uses_supervisor_without_asr_environment(self):
        with patch("compute.required_card", side_effect=AssertionError), patch("compute.stage_environment", return_value=("python", {})), patch("gpu_process.supervise", return_value=0) as launch:
            compute.launch(None, ["unused", "worker.py"], {"device": "cpu", "speakers_device": "amd-rocm"}, "speakers", None, None)
            self.assertEqual(launch.call_args.args[1][-1], "worker.py")
            self.assertEqual(launch.call_args.args[2]["LT_GPU_GATE"], "1")

    def test_cpu_retry_reuses_finished_transcription_and_leaves_other_failure(self):
        from jobs import optional_stages
        from pathlib import Path
        original = {"segments": [{"text": "test"}], "stage_execution": {"transcribe": {"actual_device": "cuda"}}}
        failed = {"stage": "speakers", "code": "GPU_COMPONENT_MISSING"}
        state = {"effective_settings": resolve({"align": "word", "speakers": 2, "align_device": "amd-rocm",
                                               "speakers_device": "amd-rocm"}),
                 "checkpoints": {"transcribe": {"revision_id": "original"}},
                 "optional_stages": {"speakers": {"status": "failed", "error": failed}}}
        cpu = {"stage_execution": {"align": {"actual_device": "cpu", "cpu_fallback": True}},
               "worker_seconds": 2, "worker_peak_bytes": 100, "segments": original["segments"]}
        fallback = {"stage": "align", "reason": "GPU_OUT_OF_MEMORY"}
        with patch("jobs.save"), patch("jobs.checkpoint") as checkpoint, patch("local_models.require_files"), patch("jobs.run_worker", return_value=cpu) as execute:
            result, errors = optional_stages(Path("."), state, Path("audio"), original, Path("."), fallback)
        self.assertEqual(execute.call_count, 1)
        self.assertEqual(execute.call_args.args[2], "align")
        self.assertEqual(checkpoint.call_args.args[-1], "align")
        self.assertEqual(result["stage_execution"]["transcribe"], original["stage_execution"]["transcribe"])
        self.assertEqual(errors, [failed])

    def test_cleanup_pending_stops_before_next_stage_and_records_failure(self):
        from pathlib import Path
        from jobs import optional_stages
        state = {"effective_settings": resolve({"align": "word", "speakers": 2})}
        error = Problem("GPU_CLEANUP_PENDING", "still active", 3)
        with patch("local_models.require_files"), patch("jobs.run_worker", side_effect=error) as execute, patch("jobs.save") as save:
            with self.assertRaises(Problem):
                optional_stages(Path("."), state, Path("audio"), {"segments": [{"text":"test"}]}, Path("."))
        self.assertEqual(execute.call_count, 1)
        self.assertEqual(save.call_args.kwargs["optional_stages"]["align"]["error"]["code"], "GPU_CLEANUP_PENDING")
