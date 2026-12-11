"""CLI backend contracts and ownership of Windows child processes."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import compute
import gpu_process
from compute_worker import gpu_error
from runtime import Problem, resolve


class BackendTests(unittest.TestCase):
    def test_precision_depends_on_backend(self):
        self.assertEqual(resolve({})["compute_type"], "int8")
        self.assertEqual(resolve({"device":"amd-rocm"})["compute_type"], "float16")
        for request in ({"device":"amd-rocm","model":"large-v3"}, {"device":"amd-rocm","compute_type":"int8"},
                        {"device":"cpu","compute_type":"float16"}, {"device":"nvidia-cuda","compute_type":"int8"}):
            with self.subTest(request=request), self.assertRaises(Problem):
                resolve(request)

    def test_missing_install_and_changed_signature(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with patch.object(compute, "gpu_python", return_value=folder/"missing"):
                self.assertEqual(compute.amd_status()["code"], "GPU_COMPONENT_MISSING")
            cache = folder/".amd-ready.json"
            cache.write_text('{"signature":"old","result":{"ready":true}}')
            with patch.object(compute,"RUNS",folder), patch.object(compute,"gpu_python",return_value=Path(sys.executable)):
                with patch.object(compute,"signature",return_value=("old",[{"DriverVersion":"test"}])):
                    self.assertTrue(compute.amd_status()["ready"])
                with patch.object(compute,"signature",return_value=("new",[{"DriverVersion":"test"}])):
                    self.assertFalse(compute.amd_status()["ready"])

    def test_gpu_failure_reason(self):
        self.assertEqual(gpu_error(RuntimeError("hipErrorOutOfMemory"))["code"], "GPU_OUT_OF_MEMORY")
        self.assertEqual(gpu_error(FileNotFoundError("DLL"))["code"], "GPU_COMPONENT_INVALID")
        self.assertEqual(gpu_error(RuntimeError("hipErrorInvalidDevice"))["code"], "GPU_INITIALIZATION_FAILED")

    def test_pending_exit_only_terminates_owned_tree(self):
        with tempfile.TemporaryDirectory() as tmp, open(os.devnull,"wb") as log:
            folder = Path(tmp)
            unrelated = subprocess.Popen([sys._base_executable,"-c","import time;time.sleep(30)"])
            self.addCleanup(unrelated.wait)
            self.addCleanup(unrelated.terminate)
            # A live process with a reported exit code recreates the Windows
            # handle/exit-code disagreement without depending on a GPU driver.
            def reported_exit(handle, code):
                code._obj.value = 73
                with self.assertRaises(Problem) as pending:
                    gpu_process.require_idle(folder)
                self.assertEqual(pending.exception.info["code"],"GPU_CLEANUP_PENDING")
                return True
            with patch.object(gpu_process,"get_exit",side_effect=reported_exit), self.assertRaises(Problem) as err:
                gpu_process.supervise(folder,[sys._base_executable,"-c",
                    "import sys,time;sys.stdin.buffer.read(1);time.sleep(30)"],os.environ.copy(),log)
            self.assertEqual(err.exception.info["code"],"GPU_WORKER_EXIT_STALLED")
            gpu_process.require_idle(folder)
            self.assertIsNone(unrelated.poll())
