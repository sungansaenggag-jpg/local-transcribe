"""Independent Windows CT2 FP16 smoke test on the bundled public fixture."""
import argparse
import hashlib
import json
import os
import sys
import sysconfig
from importlib.metadata import version
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compute_fixture import fixture_path, AUDIO_HASH
from runtime import Problem
from amd_runtime import NATIVE_SHA256, PINS, enumerate_devices, require, verify_loaded


def checked_file(path, expected):
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    require(actual == expected, "SHA-256 mismatch: " + path.name)


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise RuntimeError("Local smoke test requires only local files")


def inspect(args, report):
    report["step"] = "environment"
    cuda = args.backend == "nvidia-cuda"
    if cuda:
        from cuda_runtime import NATIVE_SHA256 as cuda_hashes, prepare
        handles, versions = prepare()
        report["verified_native_files"] = len(cuda_hashes)
        report["versions"] = versions
    else:
        require(sys.platform == "win32" and sys.version_info[:2] == (3, 13), "Requires Windows and CPython 3.13")
        versions = {package: version(package) for package in PINS}
        report["versions"] = versions
        require(versions == PINS, "Package versions differ from the validated ROCm build")
        site = Path(sysconfig.get_paths()["platlib"])
        report["step"] = "native_files"
        for name, digest in NATIVE_SHA256.items():
            checked_file(site / name, digest)
        report["verified_native_files"] = len(NATIVE_SHA256)

    report["step"] = "model_and_fixture"
    folder = args.model.resolve(strict=True)
    directory = Path(__file__).resolve().parent
    assets = json.loads((directory/"asset-sha256.json").read_bytes())
    files = {Path(name).name:digest for name,digest in assets.items() if Path(name).parent.name == folder.name}
    require(len(files) == 9, "Unexpected ASR inventory")
    for name, digest in files.items():
        checked_file(folder/name, digest)
    audio = fixture_path()
    checked_file(audio, AUDIO_HASH)
    report["verified_model_files"] = len(files)

    report["step"] = "device"
    if cuda:
        from cuda_runtime import cards
        devices = cards(handles)
    else:
        handles, devices = enumerate_devices()
    report["devices"] = devices
    selected = [d for d in devices if (cuda or d["name"] == "AMD Radeon RX 7900 XTX") and
                (args.pci is None or d["pci"].lower() == args.pci.lower())]
    require(len(selected) == 1, "Select one supported GPU by PCI address")
    index = selected[0]["index"]
    import ctranslate2
    types = sorted(ctranslate2.get_supported_compute_types("cuda", index))
    report.update(device_index=index, compute_types=types)
    require("float16" in types, "FP16 unavailable")

    report["step"] = "inference"
    from compute_fixture import infer
    precision, count = infer(folder, audio, index)
    if not cuda:
        verify_loaded()
        report["verified_loaded_modules"] = 4
    report.update(step="completed", ready=True, backend="CTranslate2 CUDA" if cuda else "CTranslate2 ROCm",
                  actual=precision, segments=count, model_folder=folder.name)


def main():
    if os.environ.get("LT_DIAGNOSTIC_GATE") == "1" and sys.stdin.buffer.read(1) != b"G":
        return 3
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True, help="Pinned local ASR model directory")
    parser.add_argument("--pci", help="Optional PCI bus address")
    parser.add_argument("--backend", choices=("amd-rocm", "nvidia-cuda"), default="amd-rocm")
    args = parser.parse_args()
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    sys.addaudithook(offline)
    report = {"ready": False}
    try:
        inspect(args, report)
    except Problem as exc:
        report.update(code=exc.info["code"], detail=str(exc))
    except Exception as exc:
        report.update(error=type(exc).__name__, detail=str(exc))
    print(json.dumps(report, ensure_ascii=True))
    return 0 if report["ready"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
