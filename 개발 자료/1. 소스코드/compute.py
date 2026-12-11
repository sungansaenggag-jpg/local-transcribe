"""Select an isolated ASR backend. No GPU packages are imported by the CPU controller."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
from datetime import datetime, timezone
import winreg

from amd_runtime import NATIVE_SHA256, PINS
from locking import locked
from outputs import json_bytes, publish
from runtime import APP, BASE, MODELS, FOLDERS, RUNS, Problem

AMD = "amd-rocm"
CUDA = "nvidia-cuda"
PROBE = APP / "amd_probe.py"


def gpu_python(backend=AMD):
    if backend == CUDA:
        root = Path(os.environ.get("LOCAL_TRANSCRIBE_CUDA_ENV", BASE / ".venv-cuda"))
        return root.resolve() / "Scripts/python.exe"
    root = Path(os.environ.get("LOCAL_TRANSCRIBE_ROCM_ENV", BASE / ".venv-rocm"))
    return root.resolve() / "Scripts/python.exe"


def native_command(python):
    try:
        cfg = (python.parents[1]/"pyvenv.cfg").read_text("utf-8")
        values = dict(line.split(" = ",1) for line in cfg.splitlines() if " = " in line)
        native = Path(values["home"])/"python.exe"
        if not native.is_absolute() or not native.is_file():
            raise ValueError("missing base interpreter")
    except (OSError,KeyError,ValueError) as exc:
        raise Problem("GPU_COMPONENT_INVALID","독립 Python 환경과 기본 인터프리터를 확인하세요.",3) from exc
    return native, os.environ | {"__PYVENV_LAUNCHER__":str(python),"LT_GPU_PREFIX":str(python.parents[1])}


def driver_keys():
    drivers = []
    key = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as display:
        for i in range(winreg.QueryInfoKey(display)[0]):
            name = winreg.EnumKey(display, i)
            if name.isdecimal():
                with winreg.OpenKey(display, name) as card:
                    values = {}
                    for field in ("DriverDesc", "DriverVersion", "MatchingDeviceId", "DriverDate"):
                        try:
                            values[field] = winreg.QueryValueEx(card, field)[0]
                        except FileNotFoundError:
                            pass
                    identity = values.get("MatchingDeviceId","").upper()
                    values["vendor"] = next((name for code,name in (("1002","AMD"),("10DE","NVIDIA"),("8086","Intel"))
                                             if "VEN_"+code in identity), None)
                    drivers.append(values)
    return drivers


def signature(backend=AMD, model_key="turbo"):
    exe = gpu_python(backend)
    site = exe.parents[1] / "Lib/site-packages"
    model = MODELS / FOLDERS[model_key]
    files = [exe, exe.parents[1]/"pyvenv.cfg", PROBE, APP/"amd_runtime.py",
             APP/"asset-sha256.json", APP/"compute_fixture.py"]
    if backend == CUDA:
        from cuda_runtime import PINS as pins
        files.extend([APP/"cuda_runtime.py", APP/"stage_device.py"])
        native_folders = ("torch/lib", "ctranslate2")
        files.extend((site/"ctranslate2").glob("*.pyd"))
    else:
        pins = PINS
        files.extend(site / name for name in NATIVE_SHA256)
        native_folders = ("_rocm_sdk_core/bin", "_rocm_sdk_libraries_custom/bin", "ctranslate2")
    for package in pins:
        files.extend(site.glob(package.replace("-", "_").replace(".", "_")+"-*.dist-info/METADATA"))
    for subdir in native_folders:
        files.extend((site/subdir).glob("*.dll"))
    files.extend(model.glob("*"))
    from compute_fixture import fixture_path
    files.append(fixture_path())
    for subdir in ("whisperx/assets","faster_whisper/assets"):
        files.extend((site/subdir).glob("*"))
    for name in ("whisperx/asr.py","faster_whisper/transcribe.py","ctranslate2/__init__.py"):
        files.append(site/name)
    info = []
    for path in sorted(set(files)):
        try:
            stat = path.stat()
            info.append((str(path), stat.st_size, stat.st_mtime_ns))
        except FileNotFoundError:
            info.append((str(path), None))
    drivers = driver_keys()
    visibility = [os.environ.get(k) for k in ("HIP_VISIBLE_DEVICES","ROCR_VISIBLE_DEVICES","CUDA_VISIBLE_DEVICES")]
    raw = json_bytes([info, drivers, visibility])
    return hashlib.sha256(raw).hexdigest(), drivers


def cuda_proof(result, model):
    cards = result.get("devices")
    if not isinstance(cards, list):
        return False
    matching = [card for card in cards if isinstance(card, dict) and type(card.get("index")) is int
                and card["index"] == result.get("device_index") and card.get("pci") and type(card.get("bytes")) is int and card["bytes"] > 0]
    return (result.get("ready") is True and result.get("step") == "completed"
            and result.get("backend") == "CTranslate2 CUDA" and result.get("vendor") == "NVIDIA"
            and result.get("model_folder") == FOLDERS[model] and result.get("actual") == "float16"
            and type(result.get("segments")) is int and result["segments"] > 0 and len(matching) == 1)


def backend_status(backend=AMD, model="turbo", *, test=False, pci=None):
    python = gpu_python(backend)
    if not python.is_file():
        return dict(ready=False, code="GPU_COMPONENT_MISSING", step="interpreter")
    try:
        fingerprint, drivers = signature(backend, model)
        if backend == CUDA and not any(d.get("vendor") == "NVIDIA" and d.get("DriverVersion") for d in drivers):
            return dict(ready=False, code="GPU_DEVICE_INVALID", reason="Windows에서 NVIDIA 드라이버를 찾지 못했습니다.")
        if not any(d.get("DriverVersion") for d in drivers):
            return dict(ready=False, code="GPU_DRIVER_UNKNOWN")
    except OSError as exc:
        return dict(ready=False, code="GPU_ENVIRONMENT_UNREADABLE", detail=str(exc))
    key = "amd" if backend == AMD else "cuda-" + model
    cache = RUNS / f".{key}-ready.json"
    RUNS.mkdir(parents=True, exist_ok=True)
    with locked(RUNS / f".{key}-ready.lock"):
        try:
            record = json.loads(cache.read_bytes())
        except (OSError, ValueError):
            record = {}
        if not test:
            if isinstance(record,dict) and record.get("signature") == fingerprint and isinstance(record.get("result"),dict):
                cached = record["result"]
                if backend == CUDA and cached.get("ready") and not cuda_proof(cached, model):
                    return dict(ready=False, code="GPU_DIAGNOSTIC_REQUIRED")
                return cached
            return dict(ready=False, code="GPU_DIAGNOSTIC_REQUIRED", drivers=drivers)
        command = [str(python), "-I", "-B", "-X", "utf8", str(PROBE), "--model", str(MODELS/FOLDERS[model]), "--backend", backend]
        if pci:
            command += ["--pci",pci]
        from gpu_process import supervise
        try:
            native, env = native_command(python)
            env["LT_DIAGNOSTIC_GATE"] = "1"
            directory = RUNS / f".{key}-diagnostic"
            directory.mkdir(exist_ok=True)
            with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
                code = supervise(directory,[str(native),*command[1:]],env,errors,stdout=output,timeout=180)
                output.seek(0)
                result = json.load(output)
            if code or not result.get("ready"):
                result["ready"] = False
                result["code"] = result.get("code") or {"environment":"GPU_COMPONENT_MISSING","native_files":"GPU_COMPONENT_INVALID",
                                  "device":"GPU_DEVICE_INVALID","model_and_fixture":"MODEL_MISSING"}.get(
                                      result.get("step"), "GPU_INFERENCE_FAILED")
        except Problem as exc:
            result = dict(ready=False, **exc.info)
        except (OSError, ValueError) as exc:
            result = dict(ready=False, code="GPU_DIAGNOSTIC_FAILED", detail=str(exc))
        result.update(tested_at=datetime.now(timezone.utc).isoformat(),drivers=drivers, vendor="AMD" if backend == AMD else "NVIDIA", signature=fingerprint)
        if backend == CUDA and result.get("ready") and not cuda_proof(result, model):
            result.update(ready=False, code="GPU_DIAGNOSTIC_FAILED")
        publish(cache, json_bytes(dict(signature=fingerprint,result=result)), replace=True)
        return result


def amd_status(*, test=False, pci=None):
    return backend_status(AMD, test=test, pci=pci)


def devices(args):
    selected = args.get("backend", AMD)
    model = args.get("model", "turbo")
    if selected not in (AMD, CUDA) or not isinstance(model, str) or model not in FOLDERS or (selected == AMD and model != "turbo"):
        raise Problem("INVALID_INPUT", "진단할 백엔드와 모델을 확인하세요.")
    if type(args.get("test", False)) is not bool or ("pci" in args and (
            not isinstance(args["pci"], str) or not args.get("test"))):
        raise Problem("INVALID_INPUT", "PCI 선택은 명시적 정밀 진단에서만 가능합니다.")
    from runtime import environment, ensure_ready
    env = environment()
    try:
        ensure_ready(env, "turbo")
        cpu = dict(ready=True, compute_types=env["cpu_compute_types"], backend="CTranslate2 CPU")
    except Problem as exc:
        cpu = dict(ready=False, reason=exc.info)
    try:
        adapters = driver_keys()
    except OSError:
        adapters = []
    return dict(optional_cuda=dict(installed=gpu_python(CUDA).is_file(), precision={"transcribe":"float16","align":"float32","speakers":"float32"},
                                   verification="per-model CT2 inference; confirm PyTorch forwards in stage_execution"),
                optional_rocm=dict(installed=stage_python().is_file(), verification="per-stage forward on requested device",
                                   stages=["align", "speakers"], precision="float32"),
                display_drivers=adapters, devices={"cpu": cpu,
                    AMD: amd_status(test=selected == AMD and args.get("test",False), pci=args.get("pci") if selected == AMD else None),
                    CUDA: backend_status(CUDA, model, test=selected == CUDA and args.get("test",False),
                                         pci=args.get("pci") if selected == CUDA else None)})


def required_card(backend=AMD, model="turbo"):
    result = backend_status(backend, model)
    if not result.get("ready"):
        raise Problem(result.get("code","GPU_NOT_READY"), f"{backend} 환경을 확인하고 해당 모델의 devices 정밀 진단을 실행하세요.", 3,
                      diagnostic=result)
    if backend == CUDA and not cuda_proof(result, model):
        raise Problem("GPU_DIAGNOSTIC_REQUIRED", "CUDA 모델별 실제 추론 기록을 확인하세요.", 3)
    cards = [d for d in result.get("devices",[]) if d.get("index") == result.get("device_index")]
    if len(cards) != 1 or not cards[0].get("pci") or result.get("actual") != "float16":
        raise Problem("GPU_DIAGNOSTIC_REQUIRED","저장된 장치 진단을 다시 실행하세요.",3)
    return cards[0]


def stage_python():
    root = Path(os.environ.get("LOCAL_TRANSCRIBE_ROCM_STAGES_ENV", BASE / ".venv-rocm-stages"))
    return root.resolve() / "Scripts/python.exe"


def stage_environment():
    from importlib.metadata import distribution
    python = stage_python()
    if not python.is_file():
        raise Problem("GPU_COMPONENT_MISSING", "AMD 정렬·화자 분리 전용 환경을 확인하세요.", 3)
    native, env = native_command(python)
    source = distribution("whisperx").locate_file("whisperx")
    env.update(LT_WHISPERX_SOURCE=str(source), LT_OPTIONAL_STAGE="1")
    return native, env


def launch(folder, command, settings, stage, output, log):
    optional = stage in ("align", "speakers")
    device = settings.get(stage+"_device", "cpu") if optional else settings["device"]
    if device == "cpu":
        from execution import run_child
        import subprocess
        result = run_child(command,stdout=log,stderr=subprocess.STDOUT)
        if result.returncode:
            raise Problem("WORKER_FAILED", f"{stage} 작업자 실행 실패. 작업 로그를 확인하세요.",3)
        return
    from gpu_process import supervise
    if optional and device == AMD:
        native, env = stage_environment()
    else:
        card = required_card(device, settings["model"])
        native, env = native_command(gpu_python(device))
        if optional:
            env["LT_OPTIONAL_STAGE"] = "1"
        env["LT_GPU_CARD"] = json.dumps(card)
    env["LT_GPU_GATE"] = "1"
    code = supervise(folder,[str(native),"-E","-s","-B","-X","utf8",*command[1:]],env,log)
    if code:
        error = Path(str(output)+".error")
        if error.is_file():
            info = json.loads(error.read_bytes())
            raise Problem(info["code"],info["message"],3,native_exit_code=code)
        raise Problem("GPU_WORKER_CRASH","GPU 작업자가 결과를 확정하기 전에 종료됐습니다.",3,native_exit_code=code)
