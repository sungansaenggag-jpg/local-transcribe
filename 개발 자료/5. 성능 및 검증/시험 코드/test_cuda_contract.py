"""CPU-host contracts. Simulated records below are never hardware acceptance."""
import json
import os
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

from cli import dispatch
import compute
from compute import launch
from runtime import FOLDERS, Problem, resolve
from verify_cuda import CUDA, check_execution, verified_card


class CudaContractTests(unittest.TestCase):
    def test_backend_precision_and_model_choice_are_independent(self):
        for model in ("turbo", "large-v3"):
            settings = resolve(dict(device=CUDA, model=model, speakers_device=CUDA))
            self.assertEqual(settings["model"], model)
            self.assertEqual(settings["compute_type"], "float16")
            self.assertEqual(settings["align_device"], "cpu")
        with self.assertRaises(Problem):
            resolve(dict(device=CUDA, compute_type="int8"))
        self.assertEqual(resolve(dict(align_device=CUDA))["compute_type"], "int8")

    def test_missing_cuda_is_not_replaced_by_cpu_or_rocm(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            env = {"LOCAL_TRANSCRIBE_CUDA_ENV": str(folder / "absent")}
            with patch.dict(os.environ, env), patch("gpu_process.supervise") as gpu, patch("execution.run_child") as cpu:
                settings = resolve(dict(device=CUDA, align_device=CUDA, speakers_device=CUDA))
                for stage in ("transcribe", "retry", "align", "speakers"):
                    with self.subTest(stage=stage), self.assertRaises(Problem) as denied:
                        launch(folder, ["unused"], settings, stage, folder / "absent-result.json", None)
                    self.assertEqual(denied.exception.info["code"], "GPU_COMPONENT_MISSING")
                gpu.assert_not_called()
                cpu.assert_not_called()

    def test_probe_never_uses_another_backend_as_physical_proof(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"LOCAL_TRANSCRIBE_CUDA_ENV": str(Path(tmp) / "absent"),
                   "LOCAL_TRANSCRIBE_ROCM_ENV": str(Path(tmp) / "absent-amd")}
            with patch.dict(os.environ, env), patch("gpu_process.supervise") as worker:
                reply = dispatch("devices", dict(test=True, backend=CUDA, model="large-v3"))
                self.assertIs(reply["devices"][CUDA]["ready"], False)
                self.assertEqual(reply["devices"][CUDA]["code"], "GPU_COMPONENT_MISSING")
                worker.assert_not_called()

    def test_inference_result_rejects_false_ready_missing_frames_and_wrong_pci(self):
        card = dict(index=0, pci="0000:03:00.0", bytes=123, name="fixture")
        good = dict(ready=True, actual="float16", segments=1, device_index=0, devices=[card],
                    backend="CTranslate2 CUDA", step="completed", vendor="NVIDIA", model_folder=FOLDERS["turbo"])
        self.assertEqual(verified_card(good, "turbo", card["pci"]), card)
        for changes in (dict(ready=False), dict(actual="float32"), dict(segments=0), dict(device_index=1),
                        dict(backend="CTranslate2 ROCm"), dict(model_folder=FOLDERS["large-v3"])):
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                verified_card(good | changes, "turbo", None)
        with self.assertRaises(RuntimeError):
            verified_card(good, "turbo", "0000:04:00.0")

    def test_diagnostic_cache_is_scoped_to_model_driver_and_completed_inference(self):
        card = dict(index=0, pci="0000:03:00.0", bytes=123, name="fixture")
        drivers = [{"DriverVersion": "test", "vendor": "NVIDIA"}]
        response = dict(ready=True, step="completed", backend="CTranslate2 CUDA", actual="float16",
                        model_folder=FOLDERS["turbo"], segments=1, devices=[card], device_index=0)

        def simulated_probe(folder, command, env, errors, *, stdout, timeout):
            stdout.write(json.dumps(response).encode())
            return 0

        with tempfile.TemporaryDirectory() as tmp, patch.object(compute, "RUNS", Path(tmp)), \
                patch.object(compute, "gpu_python", return_value=Path(__file__)), \
                patch.object(compute, "signature", return_value=("test-config", drivers)) as signature, \
                patch.object(compute, "native_command", return_value=("test-python", {})), \
                patch("gpu_process.supervise", side_effect=simulated_probe) as worker:
            self.assertTrue(compute.backend_status(CUDA, "turbo", test=True)["ready"])
            self.assertEqual(compute.required_card(CUDA, "turbo"), card)
            self.assertFalse(compute.backend_status(CUDA, "large-v3")["ready"])
            self.assertFalse(compute.backend_status(CUDA, "large-v3", test=True)["ready"])
            response["segments"] = 0
            self.assertFalse(compute.backend_status(CUDA, "turbo", test=True)["ready"])
            with self.assertRaises(Problem):
                compute.required_card(CUDA, "turbo")
            response["segments"] = 1
            self.assertTrue(compute.backend_status(CUDA, "turbo", test=True)["ready"])
            signature.return_value = ("changed-driver", drivers)
            self.assertFalse(compute.backend_status(CUDA, "turbo")["ready"])
            self.assertEqual(worker.call_count, 4)

    def test_all_cuda_stages_use_owned_supervisor_and_model_specific_diagnostic(self):
        card = dict(index=1, pci="0000:04:00.0", bytes=456, name="fixture")
        settings = resolve(dict(model="large-v3", device=CUDA, align_device=CUDA, speakers_device=CUDA))
        with patch.object(compute, "required_card", return_value=card) as gate, \
                patch.object(compute, "native_command", side_effect=lambda exe: ("test-python", {})), \
                patch("gpu_process.supervise", return_value=0) as worker, patch("execution.run_child") as cpu:
            for stage in ("transcribe", "retry", "align", "speakers"):
                launch(Path("."), ["caller", "worker.py"], settings, stage, Path("output"), None)
                gate.assert_called_with(CUDA, "large-v3")
                folder, command, env, log = worker.call_args.args
                self.assertEqual(env["LT_GPU_GATE"], "1")
                self.assertEqual(json.loads(env["LT_GPU_CARD"]), card)
                self.assertEqual(env.get("LT_OPTIONAL_STAGE") == "1", stage in ("align", "speakers"))
            self.assertEqual(worker.call_count, 4)
            cpu.assert_not_called()

    def test_physical_result_gate_rejects_mixed_backend_or_unobserved_inference(self):
        card = dict(index=1, pci="0000:03:00.0", bytes=123, name="fixture")
        record = dict(requested_device=CUDA, actual_device="cuda:1", cpu_fallback=False,
                      backend="torch-cuda", physical_device=card, versions={"torch": "test"},
                      model_revision="test", actual_precision="torch.float32", gpu_forwards={"acoustic": 2})
        check_execution(record, "align", card, "turbo")
        for changes in (dict(backend="torch-rocm"), dict(actual_device="cuda:0"),
                        dict(cpu_fallback=True), dict(gpu_forwards={}), dict(gpu_forwards={"acoustic": 0}),
                        dict(physical_device=card | {"pci": "other"}), dict(actual_precision="torch.float16")):
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                check_execution(record | changes, "align", card, "turbo")

    def test_simulated_worker_exit_and_cancel_release_owned_windows_processes(self):
        from execution import Cancelled, attempt_marker
        from gpu_process import require_idle
        card = {"index": 0}
        settings = resolve({"device": CUDA, "align_device": CUDA})
        with tempfile.TemporaryDirectory() as tmp, open(os.devnull, "wb") as log:
            folder = Path(tmp)
            raw = folder / "output.json"
            marker = folder / "cancel"
            with patch.object(compute, "required_card", return_value=card), patch.object(
                    compute, "native_command", return_value=(sys._base_executable, os.environ.copy())):
                # Only the device and worker body are simulated. The Windows supervisor is real.
                script = "import sys; assert sys.stdin.buffer.read(1) == b'G'; sys.exit(17)"
                with self.assertRaises(Problem) as failure:
                    launch(folder, ["caller", "-c", script], settings, "transcribe", raw, log)
                self.assertEqual(failure.exception.info["code"], "GPU_WORKER_CRASH")
                self.assertEqual(failure.exception.info["native_exit_code"], 17)
                require_idle(folder)
                script = ("import sys, time; from pathlib import Path; "
                          "assert sys.stdin.buffer.read(1) == b'G'; Path(sys.argv[1]).touch(); time.sleep(20)")
                token = attempt_marker.set(marker)
                try:
                    with self.assertRaises(Cancelled):
                        launch(folder, ["caller", "-c", script, str(marker)], settings, "align", raw, log)
                finally:
                    attempt_marker.reset(token)
                require_idle(folder)
                self.assertFalse(raw.exists())
