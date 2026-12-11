"""Windows CUDA bindings for the optional pinned environment, loaded in a worker only."""
import ctypes
import hashlib
from importlib.metadata import version
import os
from pathlib import Path
import sys
import sysconfig

from runtime import Problem

PINS = {"torch": "2.8.0+cu128", "torchaudio": "2.8.0+cu128", "torchvision": "0.23.0+cu128",
        "ctranslate2": "4.6.0", "faster-whisper": "1.2.0", "whisperx": "3.8.7rc1",
        "pyannote.audio": "4.0.4", "transformers": "4.57.6", "torchcodec": "0.7.0"}
DLLS = ("cudart64_12.dll", "cublasLt64_12.dll", "cublas64_12.dll", "cudnn64_9.dll")


# Upstream wheel RECORD digests for the loaded native components.
NATIVE_SHA256 = {
    "ctranslate2/_ext.cp313-win_amd64.pyd": "bc0e023166c54ca592adaac0709cdcca57f3d440d1b09b3943a6855fd28e0dcb",
    "ctranslate2/ctranslate2.dll": "c2a933043b4db2de21e1dcba94a5cfa8ef39e3ddfdfd14be2b9bc2e1cd55be2b",
    "ctranslate2/cudnn64_9.dll": "c07cc47f2fa4a566593c7af4aa7e57edf09a985a0fddd14cb8d6f456e252af05",
    "ctranslate2/libiomp5md.dll": "0b63b72e3db22583c64f21f4675738152adf9674b3c47011a7acb4744dc7d992",
    "torch/lib/cublas64_12.dll": "9513540e4ec4c51ee9e7304138c2cc255c29a8c181f9e80c38efa25738becd99",
    "torch/lib/cublasLt64_12.dll": "b199d1ff892a81b7fd3d57ba1781549609b41500b36008fef326038393ad46c7",
    "torch/lib/cudart64_12.dll": "c2c9a9c22a9bcba90e261825968836787b331038047a26770cffb7a583c28344",
    "torch/lib/cudnn64_9.dll": "9edbcdff73b0af070eb160b2ce66e59feca04aa017351d8eedcc5e8e149967d2",
    "torch/lib/cudnn_adv64_9.dll": "f202e8ff36209ac4292fe2ef79d4539487495b3b948f0c978cc63298f43a1850",
    "torch/lib/cudnn_cnn64_9.dll": "3f03dec3b81f137f049e1d1c06ff469248eef54ff9424b3b9045fc0f69559d1a",
    "torch/lib/cudnn_engines_precompiled64_9.dll": "ebc2c1f74366b029a4350f7f9a3b109ccd5aa9b4ae02527950793dd29f7b74fb",
    "torch/lib/cudnn_engines_runtime_compiled64_9.dll": "93ab6351ca0f2b6ca842f83d284e56c427525778c14657229801a13cf8121bd8",
    "torch/lib/cudnn_graph64_9.dll": "a933efeb280a3252297f92d79f7e83003bcbc6f665872d11645d1dbbab9cb598",
    "torch/lib/cudnn_heuristic64_9.dll": "458175f12771a35de0ea39c04250d727c2424d42a7ffe0bc987ae81204748fba",
    "torch/lib/cudnn_ops64_9.dll": "851d8f4191a24b322b0be738d191a3159455f0da4db47a19f5cc7ad6e55edf61"
}


def prepare(*, verify=True):
    if (sys.platform != "win32" or sys.version_info[:3] != (3, 13, 13) or
            Path(sys.prefix).resolve() != Path(os.environ["LT_GPU_PREFIX"]).resolve()):
        raise Problem("GPU_COMPONENT_INVALID", "독립 CUDA Python 3.13.13 환경을 확인하세요.", 3)
    versions = {name: version(name) for name in PINS}
    if versions != PINS:
        raise Problem("GPU_COMPONENT_INVALID", "CUDA 패키지 버전이 장부와 다릅니다.", 3, versions=versions)
    site = Path(sysconfig.get_paths()["platlib"])
    if verify:
        for name, digest in NATIVE_SHA256.items():
            with (site / name).open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    raise Problem("GPU_COMPONENT_INVALID", "CUDA 라이브러리 SHA-256이 다릅니다.", 3, file=name)
    lib = site / "torch/lib"
    directory = os.add_dll_directory(str(lib))
    # CT2 also opens cuBLAS by name. Keep these pinned modules loaded for the worker lifetime.
    os.environ["PATH"] = str(lib) + os.pathsep + os.environ["PATH"]
    modules = [ctypes.WinDLL(str(lib / name)) for name in DLLS]
    import torch
    if torch.version.cuda != "12.8" or torch.version.hip or not (90000 <= (torch.backends.cudnn.version() or 0) < 100000):
        raise Problem("GPU_COMPONENT_INVALID", "CUDA 12.8 및 cuDNN 9 Windows 빌드를 확인하세요.", 3)
    versions.update(cuda=torch.version.cuda, cudnn=str(torch.backends.cudnn.version()))
    for key, getter in (("cuda_runtime", modules[0].cudaRuntimeGetVersion),
                        ("cuda_driver_api", modules[0].cudaDriverGetVersion)):
        value = ctypes.c_int()
        getter.argtypes = [ctypes.POINTER(ctypes.c_int)]
        getter.restype = ctypes.c_int
        if getter(ctypes.byref(value)) == 0:
            versions[key] = str(value.value)
    return (directory, *modules), versions


def cards(handles):
    import torch
    cudart = handles[1]
    bus_id = cudart.cudaDeviceGetPCIBusId
    bus_id.argtypes = [ctypes.POINTER(ctypes.c_char), ctypes.c_int, ctypes.c_int]
    bus_id.restype = ctypes.c_int
    result = []
    for index in range(torch.cuda.device_count()):
        pci = ctypes.create_string_buffer(32)
        if bus_id(pci, len(pci), index) != 0:
            raise Problem("GPU_DEVICE_INVALID", "CUDA 장치의 PCI 주소를 읽지 못했습니다.", 3)
        props = torch.cuda.get_device_properties(index)
        result.append(dict(index=index, name=props.name, pci=pci.value.decode("ascii").lower(),
                           bytes=props.total_memory, capability=[props.major, props.minor]))
    return result


def bind():
    import json
    handles, versions = prepare(verify=False)
    selected = json.loads(os.environ["LT_GPU_CARD"])
    if selected not in cards(handles):
        raise Problem("GPU_DEVICE_INVALID", "현재 CUDA 물리 장치가 정밀 진단 기록과 다릅니다.", 3)
    return selected, handles, versions


def bind_stage():
    selected, handles, versions = bind()
    import torch
    from stage_device import StageDevice
    device = torch.device("cuda", selected["index"])
    torch.cuda.set_device(device)
    return StageDevice(device, selected, handles, versions, "nvidia-cuda")
