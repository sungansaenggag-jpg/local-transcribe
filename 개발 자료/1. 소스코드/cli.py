"""Windows local transcription. Commands accept either positional input or a JSON request on stdin."""
import json
import math
import sys
from jobs import lookup, transcribe
from runtime import Problem, capabilities


def dispatch(command, args):
    fields = {"compute-status": ("deep",), "execution-info": ("job_id","revision_id"), "retry-cpu": ("job_id","input","stage"), "devices": ("test","pci","backend","model"), "doctor": (), "capabilities": ("engine_id", "execution_path", "device", "model"),
              "probe": ("input",), "transcribe": ("input", "settings", "job_id", "validate_only","preset"),
              "presets": (), "save-preset": ("name","settings"), "cancel": ("job_id","attempt_id"),
              "resume": ("job_id","input"), "reconnect-source": ("job_id","input","expected_path"),
              "list-jobs": (), "view": ("job_id","revision_id"),
              "preview": ("job_id","revision_id","start_ms","end_ms"),
              "status": ("job_id",), "export": ("job_id", "revision_id", "formats"),
              "review": ("job_id", "revision_id", "candidate_id"),
              "retry-segment": ("job_id", "expected_revision_id", "candidate_id", "start_ms", "end_ms", "model", "vad","attempt_id","device"),
              "apply-candidate": ("job_id", "expected_revision_id", "candidate_id"),
              "restore-revision": ("job_id", "expected_revision_id", "revision_id")}
    if command not in fields:
        raise Problem("INVALID_INPUT", "명령을 선택하세요.", allowed=list(fields))
    for key in args:
        if key not in fields[command]:
            raise Problem("UNSUPPORTED_OPTION", "등록되지 않은 요청 필드입니다.", field=key,
                          rejected=args[key], allowed=list(fields[command]))
    if command == "compute-status":
        from compute_summary import summary
        return summary(args)
    if command == "execution-info":
        from workspace_view import execution_info
        return execution_info(args)
    if command == "retry-cpu":
        from jobs import retry_cpu
        return retry_cpu(args)
    if command == "devices":
        from compute import devices
        return devices(args)
    if command=="reconnect-source":
        from workspace_view import reconnect
        return reconnect(args)
    if command in ("list-jobs","view","preview"):
        from workspace_view import job_list,view,preview
        if command=="list-jobs":
            return job_list()
        return (view if command=="view" else preview)(args)
    if command in ("cancel","resume"):
        from jobs import cancel,resume
        return (cancel if command=="cancel" else resume)(args)
    if command in ("presets","save-preset"):
        from presets import records, save_preset
        return {"presets":records()} if command=="presets" else {"preset":save_preset(args)}
    if command == "probe":
        from audio_input import probe_media
        return probe_media(args.get("input"))
    if command == "transcribe":
        return transcribe(args)
    if command == "review":
        from quality import review
        return review(args)
    if command == "retry-segment":
        from candidates import retry
        return retry(args)
    if command in ("apply-candidate", "restore-revision"):
        from revisions import edit
        return edit(args,command)
    if command in ("status", "export"):
        return lookup(args, export=command == "export")
    if command == "capabilities":
        return capabilities(args)
    if command == "doctor":
        data = capabilities({})
        data["ready"] = all(model["ready"] for model in data["models"].values())
        if not data["ready"]:
            raise Problem("ENVIRONMENT_INVALID", "검증 환경 또는 모델 파일을 확인하세요.", 3, checks=data)
        return data
    raise Problem("INVALID_INPUT", "사용할 수 없는 명령입니다.")


def finite_number(token):
    value = float(token)
    if not math.isfinite(value):
        raise Problem("INVALID_INPUT", "유한한 JSON 숫자를 지정하세요.")
    return value


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    stage = sys.argv[1] if len(sys.argv) > 1 else ""
    args = {}
    reply = dict(api_version="1", job_id=None, status="completed", stage=stage, files={}, error=None)
    code = 0
    try:
        values = sys.argv[2:]
        if values == ["-"]:
            args = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"),
                              parse_constant=finite_number, parse_float=finite_number)
        elif len(values) == 1 and stage == "transcribe":
            args = {"input": values[0]}
        elif len(values) == 1 and stage == "status":
            args = {"job_id": values[0]}
        elif values:
            raise Problem("INVALID_INPUT", "JSON 요청은 명령 뒤에 - 를 붙이고 표준입력으로 전달하세요.")
        if not isinstance(args, dict):
            raise Problem("INVALID_INPUT", "요청에는 JSON 객체를 사용하세요.")
        reply["job_id"] = args.get("job_id")
        reply.update(dispatch(stage, args))
        if stage in ("transcribe","resume","retry-cpu") and reply["status"] in ("partial", "failed", "interrupted"):
            code = reply.get("failure_exit_code", 3)
    except Problem as exc:
        code = exc.exit_code
        reply.update(status="failed", error={"stage": stage} | exc.info)
    except (UnicodeError, json.JSONDecodeError) as exc:
        code = 2
        reply.update(status="failed", error=dict(code="INVALID_INPUT", stage=stage,
                     retryable=False, message=str(exc)))
    except Exception as exc:
        code = 3
        reply.update(status="failed", error=dict(code="WORKER_FAILED", stage=stage,
                     retryable=True, message=str(exc)))
    # Storage metadata is private to job.json. CLI clients receive usable local paths.
    reply.pop("artifact_path_base", None)
    print(json.dumps(reply, ensure_ascii=False, allow_nan=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
