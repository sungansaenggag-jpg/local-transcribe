"""Bindings used only inside the independent RX 7900 XTX PyTorch worker."""
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys
import types

from runtime import APP, Problem

PINS = {"torch": "2.9.1+rocm7.2.1", "torchaudio": "2.9.1+rocm7.2.1",
        "pyannote.audio": "4.0.4", "transformers": "4.57.6", "torchcodec": "0.8.1",
        "rocm-sdk-core": "7.2.1", "rocm-sdk-libraries-custom": "7.2.1",
        "rocm": "7.2.1", "rocm-sdk-devel": "7.2.1", "torchvision": "0.24.1+rocm7.2.1", "nltk": "3.9.4"}


def bind():
    from amd_runtime import dll_directories, enumerate_devices
    if (Path(sys.prefix).resolve() != Path(os.environ["LT_GPU_PREFIX"]).resolve()
            or sys.version_info[:3] != (3, 12, 10)):
        raise Problem("GPU_COMPONENT_INVALID", "선택 단계 전용 Python 3.12.10 환경을 확인하세요.", 3)
    versions = {name: version(name) for name in PINS}
    if versions != PINS:
        raise Problem("GPU_COMPONENT_INVALID", "선택 단계 ROCm 패키지 버전이 다릅니다.", 3, versions=versions)
    # Expose only the upstream package directory, never the CPU environment's site-packages.
    package = Path(os.environ["LT_WHISPERX_SOURCE"])
    manifest = json.loads((APP / "whisperx-stage-source.json").read_bytes())
    for name, digest in manifest["files"].items():
        if hashlib.sha256((package / name).read_bytes()).hexdigest() != digest:
            raise Problem("GPU_COMPONENT_INVALID", "WhisperX 모듈 해시가 다릅니다.", 3, file=name)
    wx = types.ModuleType("whisperx")
    wx.__path__ = [str(package)]
    sys.modules["whisperx"] = wx
    # HIP enumeration before torch import adds a repeatable cold-start delay on Windows.
    handles = dll_directories()
    import torch
    handles, cards = enumerate_devices(handles)
    candidates = [c for c in cards if c["name"] == "AMD Radeon RX 7900 XTX"]
    if len(candidates) != 1 or not torch.version.hip:
        raise Problem("GPU_DEVICE_INVALID", "검증된 RX 7900 XTX 한 개를 식별할 수 없습니다.", 3)
    card = candidates[0]
    device = torch.device("cuda", card["index"])
    torch.cuda.set_device(device)
    if torch.cuda.get_device_name(device) != card["name"]:
        raise Problem("GPU_DEVICE_INVALID", "PyTorch와 HIP 장치 식별값이 다릅니다.", 3)
    torch.backends.cudnn.enabled = False
    from stage_device import StageDevice
    return StageDevice(device, card, handles, versions | {"whisperx": manifest["version"], "hip": torch.version.hip}, "amd-rocm")
