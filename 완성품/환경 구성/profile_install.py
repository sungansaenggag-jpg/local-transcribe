"""Inspect a pinned Windows venv without importing its ML stack into the setup process."""
import base64
import csv
import hashlib
from importlib import metadata
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from prepare_amd import inventory, read

# File length sums from the approved Windows installations, excluding shared assets.
PROFILES = {
    "cpu": (".venv", None, None, 3836110994),
    "amd-asr": (".venv-rocm", "LOCAL_TRANSCRIBE_ROCM_ENV", "asr", 7484335127),
    "amd-stages": (".venv-rocm-stages", "LOCAL_TRANSCRIBE_ROCM_STAGES_ENV", "stages", 6503595202),
    "nvidia-cuda": (".venv-cuda", "LOCAL_TRANSCRIBE_CUDA_ENV", "cuda", 8103593290),
}


def target_for(profile, base, override=None):
    name, variable, _, _ = PROFILES[profile]
    path = override or (os.environ.get(variable) if variable else None) or (base / name)
    return Path(path).resolve()


def rows_for(profile):
    mode = PROFILES[profile][2]
    return inventory(mode) if mode else (read("wheels.json"), (3, 13, 13))


def free_bytes(path):
    probe = path.resolve()
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return shutil.disk_usage(probe).free if probe.exists() else None


def normalize(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def inspect_env(profile, target, *, deep=False):
    rows, python = rows_for(profile)
    wanted = {normalize(row.get("name") or row["file"].split("-")[0]): row["version"] for row in rows}
    result = dict(path=str(target), present=target.exists(), configured=False, expected_packages=len(wanted),
                  expected_python=".".join(map(str, python)), check="RECORD_SHA256+pip_check" if deep else "metadata",
                  checked_files=0, issues=[])
    issues = result["issues"]
    exe = target / "Scripts/python.exe"
    cfg_path = target / "pyvenv.cfg"
    if not exe.is_file() or not cfg_path.is_file():
        issues.append({"problem":"VENV_MISSING_OR_INCOMPLETE"})
        return result
    try:
        cfg = dict(line.split(" = ", 1) for line in cfg_path.read_text("utf-8-sig").splitlines() if " = " in line)
    except (OSError, UnicodeError):
        issues.append({"problem":"UNREADABLE_VENV_CONFIG"})
        return result
    if (cfg.get("version") != result["expected_python"] or cfg.get("include-system-site-packages") != "false"
            or not (Path(cfg.get("home", "")) / "python.exe").is_file()):
        issues.append({"problem":"BASE_PYTHON_OR_ISOLATION"})
    # Windows scripts in a moved venv may still invoke the old interpreter.
    if " -m venv " in cfg.get("command", "") and not cfg["command"].rstrip('"').casefold().endswith(str(target).casefold()):
        issues.append({"problem":"VENV_RELOCATION_REBUILD"})
    site = target / "Lib/site-packages"
    distributions = {}
    for dist in metadata.distributions(path=[str(site)]):
        try:
            package = dist.metadata
            name = normalize(package.get("Name") or "")
            if not name or not package.get("Version"):
                raise ValueError("missing package name or version")
        except (OSError, ValueError, KeyError, AttributeError):
            issues.append(dict(problem="UNREADABLE_PACKAGE_METADATA"))
            continue
        if name in wanted and name in distributions:
            issues.append(dict(package=name, problem="DUPLICATE_DISTRIBUTION"))
        distributions[name] = dist
    for name, version in wanted.items():
        dist = distributions.get(name)
        if dist is None or dist.version != version:
            issues.append(dict(package=name, problem="PACKAGE_MISSING" if dist is None else "VERSION_MISMATCH"))
            continue
        if not deep:
            continue
        try:
            files = dist.files
        except (OSError, ValueError, TypeError, csv.Error):
            issues.append(dict(package=name, problem="UNREADABLE_RECORD"))
            continue
        if not files or not any(entry.hash for entry in files):
            issues.append(dict(package=name, problem="MISSING_RECORD"))
            continue
        for entry in files:
            if not entry.hash or entry.hash.mode != "sha256":
                continue
            path = Path(dist.locate_file(entry))
            try:
                if not path.resolve().is_relative_to(target):
                    raise ValueError("RECORD_OUTSIDE_ENV")
                with path.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").digest()
                result["checked_files"] += 1
                if base64.urlsafe_b64encode(digest).decode().rstrip("=") != entry.hash.value:
                    raise ValueError("SHA256_MISMATCH")
            except (OSError, ValueError) as exc:
                issues.append(dict(package=name, file=str(entry), problem=type(exc).__name__ if isinstance(exc,OSError) else str(exc)))
    if deep and not issues:
        with_env = os.environ | {"PIP_DISABLE_PIP_VERSION_CHECK":"1", "PIP_NO_INDEX":"1"}
        code = ("import pathlib,struct,sys; assert sys.platform=='win32' and struct.calcsize('P')==8; "
                "assert pathlib.Path(sys.prefix).resolve()==pathlib.Path(sys.argv[1]); "
                "assert '.'.join(map(str,sys.version_info[:3]))==sys.argv[2]")
        for command in ([exe, "-I", "-B", "-c", code, str(target), result["expected_python"]],
                        [exe, "-I", "-B", "-m", "pip", "--isolated", "check"]):
            try:
                run = subprocess.run(command, env=with_env, capture_output=True, timeout=120)
            except (OSError, subprocess.TimeoutExpired) as exc:
                issues.append(dict(problem="INTERPRETER_OR_DEPENDENCIES", detail=type(exc).__name__))
                break
            if run.returncode:
                issues.append(dict(problem="INTERPRETER_OR_DEPENDENCIES", detail=(run.stdout+run.stderr).decode(errors="replace")[-1200:]))
                break
    result["metadata_matches"] = not issues if not deep else None
    result["configured"] = (True if deep else None) if not issues else False
    return result


def check_python(exe, expected):
    script = ("import struct,sys; assert sys.platform=='win32' and struct.calcsize('P')==8; "
              "assert '.'.join(map(str,sys.version_info[:3]))==sys.argv[1]")
    subprocess.run([exe, "-I", "-B", "-c", script, ".".join(map(str, expected))], check=True, timeout=30)


def check_target(base, target):
    product = Path(__file__).resolve().parents[1]
    private = Path(os.environ.get("LOCAL_TRANSCRIBE_RUNS", product / "프로그램/runs")).resolve()
    protected = [private, product / "프로그램", *(base / name for name in
                 ("검증용 부품", "데이터", "도구", "결과", "wheels", "cuda-wheels", "gpu-wheels", "공급 원본", "python"))]
    if any(target.is_relative_to(path.resolve()) for path in protected):
        raise ValueError("작업 데이터·프로그램·공유 부품 디렉터리 밖의 새 가상환경 경로를 선택하세요.")
    if any((parent / "pyvenv.cfg").is_file() for parent in target.parents):
        raise ValueError("다른 가상환경 내부에는 설치할 수 없습니다.")


def install_gpu(profile, base, sources, target, offline, python312, *, acquire):
    from profile_assets import prepare, stage_python
    check_target(base, target)
    if target.exists():
        result = inspect_env(profile, target, deep=True)
        if result["configured"]:
            return dict(action="reused", environment=result)
        raise ValueError(f"기존 대상 보존: {target}. 첫 문제 {result['issues'][:1]}. 새 빈 --target 경로에 다시 구성하세요.")
    if python312:
        check_python(python312, (3,12,10))
    if profile != "amd-stages":
        check_python(sys.executable, (3,13,13))
    local_only = offline or not acquire
    archives = prepare(profile, base, sources, local_only)
    if profile == "amd-stages":
        python = python312 or stage_python(base, sources, local_only)
    else:
        python = sys.executable
    command = [python, "-I", "-B", str(Path(__file__).with_name("prepare_amd.py")), PROFILES[profile][2], "--target", str(target)]
    for directory in archives:
        command.extend(["--archives", str(directory)])
    # prepare_amd's script has no sibling imports and accepts only a newly created target.
    subprocess.run(command, check=True)
    result = inspect_env(profile, target, deep=True)
    if not result["configured"]:
        raise ValueError(f"신규 환경 무결성 검사 실패: {result['issues'][:3]}")
    return dict(action="created", environment=result)
