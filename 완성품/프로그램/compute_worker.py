"""Worker-side binding and observations. GPU DLL discovery is process-local."""
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys

from runtime import FOLDERS, MODELS, Problem


def bind(settings):
    if settings["device"] == "cpu":
        return {"device":"cpu", "compute_type":"int8"}
    global _dll_handles, _cuda_versions
    if settings["device"] == "nvidia-cuda":
        from cuda_runtime import bind as bind_cuda
        card, _dll_handles, _cuda_versions = bind_cuda()
        return {"device":"cuda", "device_index":card["index"], "compute_type":"float16"}
    from amd_runtime import enumerate_devices, PINS
    if Path(sys.prefix).resolve() != Path(os.environ["LT_GPU_PREFIX"]).resolve():
        raise Problem("GPU_COMPONENT_INVALID", "GPU 인터프리터가 요청한 독립 환경과 다릅니다.",3)
    if any(version(k) != v for k,v in PINS.items()):
        raise Problem("GPU_COMPONENT_INVALID", "ROCm 패키지 버전이 진단과 다릅니다.",3)
    card = json.loads(os.environ["LT_GPU_CARD"])
    _dll_handles, devices = enumerate_devices()
    if card not in devices:
        raise Problem("GPU_DEVICE_INVALID", "장치 번호와 PCI 주소가 진단 때와 다릅니다.",3)
    return {"device":"cuda","device_index":card["index"],"compute_type":"float16"}


def ct_info(core, settings):
    backend = settings["device"]
    actual = core.device
    card = None
    if backend in ("amd-rocm", "nvidia-cuda"):
        card = json.loads(os.environ["LT_GPU_CARD"])
        if actual != "cuda" or core.compute_type != "float16" or list(core.device_index) != [card["index"]]:
            raise Problem("GPU_DEVICE_INVALID","실제 CT2 장치 또는 정밀도가 요청과 다릅니다.",3)
        if backend == "amd-rocm":
            from amd_runtime import verify_loaded
            verify_loaded()
    elif actual != "cpu":
        raise Problem("ENVIRONMENT_INVALID","CT2 CPU 장치를 확인할 수 없습니다.",3)
    model = settings["model"]
    revision = json.loads((MODELS/FOLDERS[model]/"MODEL-SOURCE.json").read_bytes())["revision"]
    return dict(requested_device=backend, actual_device=actual, backend=backend, physical_device=card,
                requested_precision=settings["compute_type"], actual_precision=core.compute_type,
                model=model,model_revision=revision,versions={p:version(p) for p in
                    ("whisperx","faster-whisper","ctranslate2","torch")} | (_cuda_versions if backend == "nvidia-cuda" else {}),cpu_fallback=False)


def torch_info(parameter, model, revision):
    return dict(requested_device="cpu",actual_device=parameter.device.type,backend="torch-cpu",
                requested_precision="model-default",actual_precision=str(parameter.dtype),
                precision_source="model_parameter",model=model,model_revision=revision,cpu_fallback=False,
                versions={p:version(p) for p in ("whisperx","torch","pyannote.audio","transformers","torchaudio")})


def gpu_error(exc, *, optional=False):
    if isinstance(exc, Problem):
        return exc.info
    detail = str(exc)
    error = detail.lower().replace(" ","")
    if isinstance(exc, MemoryError) or any(t in error for t in ("outofmemory","memoryallocation","alloc_failed")):
        code = "GPU_OUT_OF_MEMORY"
    elif optional and (isinstance(exc, (FileNotFoundError, ModuleNotFoundError)) or type(exc).__name__ == "PackageNotFoundError"):
        code = "GPU_COMPONENT_MISSING"
    elif isinstance(exc,(OSError,ImportError)) or "dll" in error:
        code = "GPU_COMPONENT_INVALID"
    elif any(t in error for t in ("device","hip","cuda","rocm")):
        code = "GPU_INITIALIZATION_FAILED"
    else:
        code = "GPU_INFERENCE_FAILED"
    return {"code":code,"message":detail,"retryable":True}
