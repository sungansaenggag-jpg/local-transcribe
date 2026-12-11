"""Run the installed Windows CLI and return compact metadata to Codex."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

DEFAULT_APP = Path(__file__).resolve().parents[4] / "완성품/프로그램"
COMMANDS = ("doctor", "capabilities", "compute-status", "devices", "execution-info", "retry-cpu",
            "probe", "transcribe", "status", "export", "cancel", "resume",
            "review", "retry-segment", "preview", "apply-candidate", "restore-revision")


def pick(record, *keys):
    return {k: record[k] for k in keys if k in record}


def device_info(row):
    info = pick(row, "ready", "code", "step", "reason", "backend", "vendor", "actual", "model_folder",
                "tested_at", "device_index", "segments", "compute_types")
    if "devices" in row:
        info["devices"] = [pick(card, "index", "pci", "name", "bytes") for card in row["devices"]]
    return info


def stage_info(row):
    info = pick(row, "requested_device", "actual_device", "backend", "actual_precision",
                "requested_precision", "model", "cpu_fallback", "gpu_forwards", "fallback_reason")
    if isinstance(row.get("physical_device"), dict):
        info["physical_device"] = pick(row["physical_device"], "index", "name", "pci")
    if isinstance(row.get("fallback_from"), dict):
        info["fallback_from"] = pick(row["fallback_from"], "job_id", "attempt_id", "reason", "requested_device")
    return info


def compact(command, reply, args):
    result = pick(reply, "api_version", "status", "stage", "job_id", "attempt_id", "revision_id",
                  "current_revision_id", "notice", "cancel_requested", "files", "optional_errors")
    if reply.get("error"):
        result["error"] = pick(reply["error"], "code", "message", "stage", "retryable", "field",
                               "missing", "allowed", "reason", "reasons", "tracks")
    if command == "compute-status":
        result.update(pick(reply, "hardware", "profiles", "setup_guide"))
    elif command == "devices":
        result["devices"] = {key: device_info(value) for key, value in reply.get("devices", {}).items()}
        result.update(pick(reply, "optional_rocm", "optional_cuda"))
    elif command == "execution-info":
        if "stage_execution" in reply:
            result["stage_execution"] = {k: stage_info(v) for k, v in reply["stage_execution"].items()}
    elif command in ("doctor", "capabilities"):
        info = (reply.get("error") or {}).get("checks", reply)
        result.update(pick(info, "ready", "models", "schema_version", "settings_schema_version",
                           "engine_id", "execution_path", "device", "optional_features"))
        if "models" in info:
            result["models"] = {k: pick(v, "ready", "reason") |
                                ({"diagnostic": device_info(v["diagnostic"])} if "diagnostic" in v else {})
                                for k, v in info["models"].items()}
        if command == "capabilities" and "settings" in info:
            result["settings"] = {k:pick(v, "type", "allowed", "default", "default_from", "editable",
                                        "constraint", "missing_for_on", "unit", "allowed_from")
                                  for k,v in info["settings"].items() if not args.setting or k in args.setting}
            if args.setting:
                result["unknown_settings"] = sorted(set(args.setting) - info["settings"].keys())
    elif command == "probe":
        result.update(pick(reply, "path", "container", "video_timeline", "tracks"))
    elif command == "preview":
        result.update(pick(reply, "path", "start_ms", "end_ms", "track"))
    elif command in ("review", "retry-segment"):
        if "regions" in reply:
            regions = reply["regions"]
            page = regions[args.offset:args.offset + 5]
            result.update(region_count=len(regions), coverage_level=reply["coverage_level"],
                          regions=[pick(r, "start_ms", "end_ms") |
                                   {"reasons":dict(Counter(s["reason"] for s in r["signals"]))} for r in page])
            if args.offset + len(page) < len(regions):
                result["next_offset"] = args.offset + len(page)
        if "candidate" in reply:
            candidate = reply["candidate"]
            comparison = candidate["comparison"]
            result.update(candidate_id=candidate["candidate_id"], request=candidate["request"],
                          apply_blocks=comparison["apply_blocks"],
                          candidate_region_count=len(reply["candidate_quality"]["regions"]))
            if candidate.get("execution"):
                result["execution"] = stage_info(candidate["execution"])
            if args.compare:
                for key in ("before", "after"):
                    value = comparison[key]
                    result[key] = value if len(value) <= 300 else value[:300] + "…"
                result["before_includes_context"] = comparison["before_includes_context"]
    else:
        result.update(pick(reply, "effective_settings", "optional_stages", "replayed"))
        if reply.get("fallback_from"):
            result["fallback_from"] = pick(reply["fallback_from"], "job_id", "attempt_id", "requested_device", "reason")
    if not result.get("files"):
        result.pop("files", None)
    return result


def copy_export(files, fmt, destination):
    if fmt not in files:
        raise ValueError("해당 형식의 결과 파일이 없습니다.")
    path = Path(destination).resolve()
    if path.exists():
        raise FileExistsError("같은 이름의 파일이 있습니다. 새 저장 경로를 지정하세요.")
    # On Windows rename publishes the completed file and refuses an existing destination.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        shutil.copyfile(files[fmt], temp)
        temp.rename(path)
    finally:
        temp.unlink(missing_ok=True)
    return str(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument("input", nargs="?", help="audio/video path for probe or transcribe")
    parser.add_argument("--stdin", action="store_true", help="read UTF-8 CLI request object from stdin")
    parser.add_argument("--setting", action="append", help="return one capabilities setting (repeatable)")
    parser.add_argument("--offset", type=int, default=0, help="skip review regions")
    parser.add_argument("--compare", action="store_true", help="return a short before/after excerpt")
    parser.add_argument("--approved-target", help="explicitly approved candidate or revision UUID for a change")
    parser.add_argument("--copy", nargs=2, metavar=("FORMAT", "NEW_FILE"), help="also copy one export to a new file")
    args = parser.parse_args()
    request = json.loads(sys.stdin.buffer.read().decode("utf-8-sig")) if args.stdin else {}
    if not isinstance(request, dict):
        raise ValueError("요청은 JSON 객체여야 합니다.")
    if args.setting and args.command != "capabilities":
        raise ValueError("설정 필터는 capabilities에 사용하세요.")
    if args.offset < 0 or (args.offset and args.command != "review"):
        raise ValueError("검토 목록의 시작 번호는 0 이상의 정수입니다.")
    if args.compare and args.command not in ("review", "retry-segment"):
        raise ValueError("본문 비교는 후보를 검토할 때만 사용하세요.")
    if args.command in ("apply-candidate", "restore-revision"):
        target = request.get("candidate_id" if args.command == "apply-candidate" else "revision_id")
        if not target or args.approved_target != target:
            raise ValueError("사용자가 선택한 대상의 번호를 --approved-target으로 확인하세요.")
    if args.copy and (args.command not in ("transcribe", "export") or request.get("validate_only")):
        raise ValueError("파일 복사는 실제 전사 또는 내보내기에 사용하세요.")
    if args.input is not None:
        if args.command not in ("probe", "transcribe") or "input" in request:
            raise ValueError("입력 파일은 probe 또는 transcribe 요청에 한 번만 지정하세요.")
        request["input"] = args.input
    if "input" in request:
        if not isinstance(request["input"], str) or "://" in request["input"]:
            raise ValueError("이 PC에서 열 수 있는 파일 경로를 지정하세요.")
        request["input"] = str(Path(request["input"]).resolve())
    app = Path(os.environ.get("LOCAL_TRANSCRIBE_APP", DEFAULT_APP))
    components = Path(os.environ.get("LOCAL_TRANSCRIBE_COMPONENTS", app.parent / "검증"))
    if not components.is_absolute():
        raise ValueError("LOCAL_TRANSCRIBE_COMPONENTS에는 신뢰하는 부품 폴더의 절대 경로를 지정하세요.")
    interpreter = components / ".venv/Scripts/python.exe"
    if not app.is_absolute() or not (app/"cli.py").is_file():
        raise ValueError("설치 경로를 확인하세요. LOCAL_TRANSCRIBE_APP에는 신뢰하는 프로그램 폴더의 절대 경로를 지정합니다.")
    if not interpreter.is_file():
        if args.command == "compute-status":
            interpreter = Path(sys.executable)
        else:
            guide = app.parent / "환경 구성/선택 환경 구성 안내.md"
            raise ValueError(f"CPU 기본 환경을 먼저 구성하세요. 설치 안내: {guide}")
    env = os.environ | {"PYTHONDONTWRITEBYTECODE":"1", "HF_HUB_OFFLINE":"1", "TRANSFORMERS_OFFLINE":"1",
                        "HF_HUB_DISABLE_TELEMETRY":"1", "PYANNOTE_METRICS_ENABLED":"0"}
    env.pop("PYTHONPATH", None)
    child = subprocess.run([interpreter, "-B", "-X", "utf8", app/"cli.py", args.command, "-"],
                           cwd=app, env=env, input=json.dumps(request).encode(), capture_output=True)
    if not child.stdout.strip():
        raise RuntimeError(f"CLI 응답이 없습니다. 실행 환경과 작업 폴더 권한을 확인하세요 (종료 {child.returncode}).")
    reply = json.loads(child.stdout)
    if reply.get("api_version") != "1":
        raise RuntimeError("설치된 CLI 버전을 확인하세요.")
    result = compact(args.command, reply, args)
    if args.copy and reply.get("status") in ("completed", "partial"):
        try:
            result["copied_file"] = copy_export(reply.get("files", {}), *args.copy)
        except (ValueError, OSError) as exc:
            result["copy_error"] = str(exc)
            print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
            return child.returncode or 3
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    return child.returncode


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError) as exc:
        print(json.dumps({"status":"failed","error":{"code":"SKILL_REQUEST_FAILED","message":str(exc)}},
                         ensure_ascii=False))
        sys.exit(2)
