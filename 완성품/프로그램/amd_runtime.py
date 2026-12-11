"""ROCm libraries are loaded only inside the selected AMD interpreter."""
import ctypes
import os
from pathlib import Path
import sysconfig


NATIVE_SHA256 = {
    "ctranslate2/_ext.cp313-win_amd64.pyd": "63b49b23fe791fcbb0c118c4fc9cb934e4dd6b11fe508f69e0897f5db2b5ff6f",
    "ctranslate2/ctranslate2.dll": "31d030d865ce934f4da582d4775be32dc7fb9850d111941aa1e41fccd3b3da59",
    "ctranslate2/libiomp5md.dll": "982233366b0afcda1e0f55a0b134097e35b779613f54ddb69e685e6cd06b755f",
    "_rocm_sdk_core/bin/amd_comgr0702.dll": "e6cbc0ad87b1a22f61e8bdb348f3ed2d60a2553129b78db1c36275ba6ecc1f27",
    "_rocm_sdk_core/bin/amdhip64_7.dll": "c1f0125424ea5f532a1586aa99e1db4449b95b6d1fab16fc817cf37934d1e4fa",
    "_rocm_sdk_libraries_custom/bin/hipblas.dll": "53e17de23833e898aaae95d32d5195cea55083c63d167102f4a6b367557ae9a1",
    "_rocm_sdk_libraries_custom/bin/libhipblaslt.dll": "7be13e4e68438709d6abe04c2600ffff4e799a96b755c9f28e01ca21e352cfe0",
    "_rocm_sdk_libraries_custom/bin/rocblas.dll": "128db8aab6a99121e83337982bb79eb3e15c5003eb3476530e762cdb99579214"
}
PINS = {"torch":"2.8.0+cpu","torchaudio":"2.8.0+cpu","whisperx":"3.8.7rc1","pyannote.audio":"4.0.4","ctranslate2": "4.9.2", "faster-whisper": "1.2.0",
        "rocm-sdk-core": "7.2.0.dev0", "rocm-sdk-libraries-custom": "7.2.0.dev0"}
TURBO = "faster-whisper-large-v3-turbo"


def require(test, message):
    if not test:
        raise ValueError(message)


def dll_directories():
    site = Path(sysconfig.get_paths()["platlib"])
    bins = [site / "_rocm_sdk_core/bin", site / "_rocm_sdk_libraries_custom/bin"]
    # Retain both handles until model inference and DLL provenance checks finish.
    handles = [os.add_dll_directory(str(p)) for p in bins]
    os.environ["PATH"] = os.pathsep.join(map(str, bins)) + os.pathsep + os.environ["PATH"]
    return handles


def enumerate_devices(handles=None):
    if handles is None:
        handles = dll_directories()
    site = Path(sysconfig.get_paths()["platlib"])
    hip = ctypes.WinDLL(str(site / "_rocm_sdk_core/bin/amdhip64_7.dll"))
    count = ctypes.c_int()
    require(hip.hipGetDeviceCount(ctypes.byref(count)) == 0, "HIP enumeration failed")
    devices = []
    for index in range(count.value):
        name = ctypes.create_string_buffer(256)
        pci = ctypes.create_string_buffer(32)
        total = ctypes.c_size_t()
        require(hip.hipDeviceGetName(name, 256, index) == 0 and
                hip.hipDeviceGetPCIBusId(pci, 32, index) == 0 and
                hip.hipDeviceTotalMem(ctypes.byref(total), index) == 0, "HIP device properties unavailable")
        devices.append(dict(index=index, name=name.value.decode(), pci=pci.value.decode(), bytes=total.value))
    return handles, devices


def verify_loaded():
    site = Path(sysconfig.get_paths()["platlib"])
    kernel = ctypes.WinDLL("kernel32")
    kernel.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
    kernel.GetModuleHandleW.restype = ctypes.c_void_p
    kernel.GetModuleFileNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint]
    for relative in ("_rocm_sdk_core/bin/amdhip64_7.dll", "_rocm_sdk_libraries_custom/bin/rocblas.dll",
                     "_rocm_sdk_libraries_custom/bin/hipblas.dll", "ctranslate2/ctranslate2.dll"):
        path = site / relative
        handle = kernel.GetModuleHandleW(path.name)
        name = ctypes.create_unicode_buffer(8192)
        require(handle and kernel.GetModuleFileNameW(handle, name, len(name)) and
                Path(name.value).resolve() == path.resolve(), "Unexpected loaded DLL: " + path.name)
