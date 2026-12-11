"""Read local Windows CPU and graphics inventory without loading an inference runtime."""
import ctypes
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from ctypes import wintypes
from uuid import UUID
import winreg


class Luid(ctypes.Structure):
    _fields_ = [("low", wintypes.DWORD), ("high", wintypes.LONG)]


class AdapterDesc1(ctypes.Structure):
    _fields_ = [
        ("description", wintypes.WCHAR * 128), ("vendor", wintypes.UINT),
        ("device", wintypes.UINT), ("subsystem", wintypes.UINT), ("revision", wintypes.UINT),
        ("dedicated_video", ctypes.c_size_t), ("dedicated_system", ctypes.c_size_t),
        ("shared_system", ctypes.c_size_t), ("luid", Luid), ("flags", wintypes.UINT),
    ]


def method(interface, slot, result, *args):
    table = ctypes.cast(interface, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *args)(table[slot])


def check(hr, operation):
    if hr < 0:
        raise OSError(f"{operation} HRESULT 0x{hr & 0xffffffff:08x}")


def adapter_record(desc, driver_version):
    if desc.flags & 2:  # DXGI_ADAPTER_FLAG_SOFTWARE, including Microsoft WARP
        return None
    return dict(vendor={0x1002: "AMD", 0x10de: "NVIDIA", 0x8086: "Intel"}.get(desc.vendor),
                name=desc.description.strip(), vendor_id=f"{desc.vendor:04x}", device_id=f"{desc.device:04x}",
                dxgi_luid=f"{desc.luid.high & 0xffffffff:08x}:{desc.luid.low:08x}",
                dedicated_vram_bytes=desc.dedicated_video, shared_system_bytes=desc.shared_system,
                driver_version=driver_version)


def graphics():
    # Both GetDesc1 and CheckInterfaceSupport operate on the same COM adapter.
    # DXGI enumeration order is not a CUDA/HIP or PCI device index.
    iid_factory = UUID("770aae78-f26f-4dba-a829-253c83d1b387").bytes_le
    iid_device = UUID("54ec77fa-1377-44e6-8c32-88fd5f44c84c").bytes_le
    create = ctypes.WinDLL("dxgi", winmode=0x800).CreateDXGIFactory1
    pointer = ctypes.c_void_p
    create.argtypes = [pointer, ctypes.POINTER(pointer)]
    create.restype = wintypes.LONG
    factory = pointer()
    check(create(iid_factory, ctypes.byref(factory)), "CreateDXGIFactory1")
    adapters = []
    try:
        enumerate_one = method(factory, 12, wintypes.LONG, wintypes.UINT, ctypes.POINTER(pointer))
        index = 0
        while True:
            adapter = pointer()
            hr = enumerate_one(factory, index, ctypes.byref(adapter))
            if hr & 0xffffffff == 0x887a0002:  # DXGI_ERROR_NOT_FOUND
                break
            check(hr, "EnumAdapters1")
            try:
                desc = AdapterDesc1()
                describe = method(adapter, 10, wintypes.LONG, ctypes.POINTER(AdapterDesc1))
                check(describe(adapter, ctypes.byref(desc)), "GetDesc1")
                number = ctypes.c_uint64()
                query = method(adapter, 9, wintypes.LONG, pointer, ctypes.POINTER(ctypes.c_uint64))
                version = None
                if query(adapter, iid_device, ctypes.byref(number)) == 0 and number.value:
                    version = ".".join(str((number.value >> bit) & 0xffff) for bit in (48, 32, 16, 0))
                row = adapter_record(desc, version)
                if row:
                    adapters.append(row)
            finally:
                method(adapter, 2, wintypes.ULONG)(adapter)
            index += 1
    finally:
        method(factory, 2, wintypes.ULONG)(factory)
    return adapters


def status():
    cpu = dict(name=None, architecture=platform.machine(), logical_processors=os.cpu_count())
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            cpu["name"] = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    except OSError:
        pass
    try:
        return dict(cpu=cpu, adapters=graphics(), enumeration="completed", source="DXGI")
    except OSError as exc:
        return dict(cpu=cpu, adapters=[], enumeration="unavailable", source="DXGI", error=str(exc))


def cached_asr(profile, runs):
    """Run only in the read-only child with the requested product paths."""
    app = Path(__file__).resolve().parents[1] / "프로그램"
    sys.path.insert(0, str(app))
    from compute import AMD, CUDA, FOLDERS, signature

    nvidia = profile == "nvidia-cuda"
    models = ("turbo", "large-v3") if nvidia else ("turbo",)
    reports = {}
    for model in models:
        key = "cuda-" + model if nvidia else "amd"
        path = runs / f".{key}-ready.json"
        try:
            if path.is_symlink() or path.stat().st_size > 1024 * 1024:
                raise ValueError("unusable diagnostic")
            record = json.loads(path.read_bytes())
            fingerprint, drivers = signature(CUDA if nvidia else AMD, model)
            result = record["result"]
            if record["signature"] != fingerprint or result["signature"] != fingerprint:
                reports[model] = {"state": "stale"}
                continue
            vendor = "NVIDIA" if nvidia else "AMD"
            if not any(driver.get("vendor") == vendor and driver.get("DriverVersion") for driver in drivers):
                reports[model] = {"state": "driver_unconfirmed"}
                continue
            if result.get("ready") is False:
                reports[model] = {"state": "diagnostic_failed"}
                continue
            cards = [card for card in result["devices"] if card["index"] == result["device_index"]]
            valid = (result["ready"] is True and result["step"] == "completed"
                     and result["model_folder"] == FOLDERS[model] and result["vendor"] == vendor
                     and result["backend"] == ("CTranslate2 CUDA" if nvidia else "CTranslate2 ROCm")
                     and result["actual"] == "float16" and type(result["segments"]) is int and result["segments"] > 0
                     and len(cards) == 1 and cards[0]["pci"] and cards[0]["bytes"] > 0)
            reports[model] = ({"state": "passed_cached_inference", "card": cards[0]["name"],
                               "pci": cards[0]["pci"], "tested_at": result["tested_at"]}
                              if valid else {"state": "incomplete"})
        except FileNotFoundError:
            reports[model] = {"state": "not_tested"}
        except (OSError, KeyError, ValueError, TypeError):
            reports[model] = {"state": "unreadable"}
    return reports


def evidence(profile, base, installed, runs=None, env_root=None):
    """Summarize evidence scope. A detected GPU or an installed package cannot prove inference."""
    references = {"cpu": "CPU v1.0.0 공개 시험 자료",
                  "amd-asr": "RX 7900 XTX Turbo FP16 공개 시험 자료",
                  "amd-stages": "RX 7900 XTX 한국어·영어·일본어 정렬 및 Community-1 공개 시험 자료",
                  "nvidia-cuda": None}
    result = dict(environment_configured=installed, current_inference="unverified",
                  project_quality_reference=references[profile], current_quality="unverified")
    if profile in ("amd-stages", "nvidia-cuda"):
        result["optional_stage_inference"] = "작업 결과의 stage_execution에서 실제 장치와 순전파 확인 필요"
    if not installed or runs is None or profile not in ("amd-asr", "nvidia-cuda"):
        return result
    var = "LOCAL_TRANSCRIBE_CUDA_ENV" if profile == "nvidia-cuda" else "LOCAL_TRANSCRIBE_ROCM_ENV"
    env = os.environ | {"LOCAL_TRANSCRIBE_COMPONENTS": str(Path(base).resolve())}
    if env_root is not None:
        env[var] = str(Path(env_root).resolve())
    # The product binds BASE and model directories at import time. Isolate those globals.
    cmd = [sys.executable, "-I", "-B", "-X", "utf8", __file__, "--cached-asr", profile, str(runs)]
    try:
        child = subprocess.run(cmd, env=env, capture_output=True, check=True, timeout=30)
        result["asr_models"] = json.loads(child.stdout)
        if any(row["state"] == "passed_cached_inference" for row in result["asr_models"].values()):
            result["current_inference"] = "model_specific_cached_asr"
    except (OSError, subprocess.SubprocessError, ValueError):
        result["current_inference"] = "diagnostic_unavailable"
    return result


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--cached-asr":
        report = cached_asr(sys.argv[2], Path(sys.argv[3]))
    else:
        report = status()
    print(json.dumps(report, ensure_ascii=True, indent=2))
