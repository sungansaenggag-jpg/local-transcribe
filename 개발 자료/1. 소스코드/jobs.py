from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from uuid import UUID, uuid4

from audio_input import decode, inspect_audio, media_offset
from execution import Cancelled, attempt_marker, check_cancel, contain_process_tree
from locking import locked
from job_artifacts import conflict, job_entry, ordinary, paths, read_record, verified, verified_json
from outputs import checksum, export_revision, json_bytes, publish
from runtime import APP, FOLDERS, MODELS, RUNS, Problem, ensure_ready, environment, resolve


def job_uuid(value):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise Problem("INVALID_INPUT", "유효한 작업 UUID를 지정하세요.")


def read_json(path):
    return json.loads(path.read_bytes())


def save(folder, state, **changes):
    manifest = job_entry(folder / "job.json")
    record = paths(folder, state | changes, to_disk=True)
    if "artifact_path_base" not in state and manifest.is_file():
        original = manifest.read_bytes()
        if "artifact_path_base" not in json.loads(original):
            publish(folder / "job.before-relative.json", original)
    publish(manifest, json_bytes(record), replace=True)
    state.update(changes)
    state["artifact_path_base"] = "job"


def existing(folder):
    manifest = job_entry(folder / "job.json")
    if not manifest.is_file():
        raise Problem("INVALID_INPUT", "작업 기록을 찾을 수 없습니다.")
    state = read_record(folder)
    if state["status"] == "running":
        with locked(folder / ".owner", wait=False) as free:
            if free:
                state = read_record(folder)
                if state["status"] == "running":
                    save(folder, state, status="interrupted", error=dict(code="WORKER_FAILED",
                         message="실행 프로세스가 종료됐습니다. 완료된 단계부터 이어서 실행하세요.",
                         retryable=True, stage=state["stage"]))
    return state


def lookup(args, export=False):
    folder = RUNS / job_uuid(args.get("job_id"))
    if not job_entry(folder).is_dir():
        raise Problem("INVALID_INPUT", "작업 번호를 확인하세요.")
    with locked(folder / ".lock"):
        state = existing(folder)
        if not export:
            marker = folder / ("cancel-"+str(state.get("attempt_id")))
            return state | {"cancel_requested":state["status"]=="running" and marker.is_file()}
        if state["status"] == "running":
            raise Problem("REQUEST_CONFLICT", "실행이 끝난 뒤 내보내세요.", 5)
        revision = args.get("revision_id")
        current = bool(revision) and revision == state.get("revision_id")
        prior = next((c for c in state.get("checkpoints", {}).values()
                      if revision and c["revision_id"] == revision), None)
        if not current and prior is None:
            raise Problem("REVISION_CONFLICT", "작업의 확정 결과판 번호를 확인하세요.", 5)
        formats = resolve({"export": args.get("formats", state["effective_settings"]["export"])})["export"]
        basis = Path(state["files"]["json"] if current else prior["json"])
        digest = state["result_sha256"] if current else prior["sha256"]
        from outputs import verify_exports
        result = verified_json(basis, digest, job_id=state["job_id"], revision_id=revision)
        verify_exports(state["files"] if current else prior.get("files", {}), result)
        files = export_revision(folder, result, formats)
        if not current:
            prior["files"] = {"json": str(basis)} | prior.get("files", {}) | files
            save(folder, state, checkpoints=state["checkpoints"])
            return state | dict(current_revision_id=state["revision_id"], revision_id=revision,
                                files=prior["files"])
        save(folder, state, files=state["files"] | files)
        return state


def checkpoint(folder, state, result, stage):
    parent = state["revision_id"]
    revision = str(uuid4())
    result.update(schema_version="2" if parent else "1", job_id=state["job_id"], revision_id=revision,
                  parent_revision_id=parent, engine_id="whisperx", execution_path="batch",
                  model_revision=state["model_revision"], settings=state["effective_settings"],
                  input_sha256=state["input_sha256"], track=state["source"]["track"],
                  time_base="decoded_audio_ms_half_open")
    if "media_offset_ms" in state["source"]:
        result["media_offset_ms"] = state["source"]["media_offset_ms"]
    path = folder / f"{revision}.json"
    publish(path, json_bytes(result))
    digest = checksum(path)
    artifact = dict(revision_id=revision, json=str(path), sha256=digest)
    notice = None
    if not result["segments"]:
        notice = "NO_TRANSCRIPT" if result.get("speaker_turns") else "NO_SPEECH"
    save(folder, state, revision_id=revision, files={"json": str(path)}, result_sha256=digest,
         last_completed_stage=stage, checkpoints=state.get("checkpoints", {}) | {stage: artifact},
         notice=notice)


def run_worker(folder, state, stage, audio, raw, fallback=None):
    check_cancel()
    save(folder, state, stage=stage)
    print(f"{state['job_id']}  {stage}", file=sys.stderr, flush=True)
    settings = state["effective_settings"]
    if fallback:
        settings = settings | {stage+"_device": "cpu"}
    command = [sys.executable, str(APP / "worker.py"), str(audio), str(raw),
               json.dumps(settings)]
    if stage != "transcribe":
        command += [stage, state["files"]["json"]]
    with job_entry(folder / "engine.log").open("ab") as log:
        from compute import launch
        launch(folder, command, settings, stage, raw, log)
    try:
        payload = read_json(raw)
        if not isinstance(payload["segments"], list) or not all(
                key in payload for key in ("worker_seconds", "worker_peak_bytes")):
            raise ValueError("invalid worker output")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Problem("WORKER_FAILED", f"{stage} 결과 파일을 읽지 못했습니다.", 3) from exc
    if fallback:
        record = payload["stage_execution"][stage]
        record.update(requested_device=fallback["requested_device"], requested_precision="float32",
                      cpu_fallback=True, fallback_from=fallback)
    if state.get("fallback_from"):
        for record in payload.get("stage_execution",{}).values():
            if stage == "transcribe":
                record.update(requested_device=state["fallback_from"]["requested_device"], requested_precision="float16",
                              cpu_fallback=True, fallback_from=state["fallback_from"])
    return payload


def optional_stages(folder, state, audio, result, tmp, fallback=None):
    from local_models import stage_assets, require_files

    settings = state["effective_settings"]
    stages = state.get("optional_stages",{}).copy()
    errors = []
    for stage in ("align", "speakers"):
        check_cancel()
        if stage in state.get("checkpoints",{}):
            if stages.get(stage,{}).get("status")!="completed":
                stages[stage]=dict(status="completed")
            continue
        if settings[stage] == "off":
            stages[stage] = dict(status="off")
        elif stage == "align" and not result["segments"]:
            stages[stage] = dict(status="skipped", reason="NO_TRANSCRIPT")
        elif fallback and fallback["stage"] != stage:
            previous = stages.get(stage, {})
            errors.append(previous.get("error") or dict(stage=stage, code="STAGE_PENDING",
                          message="남은 단계는 resume으로 이어서 실행하세요.", retryable=True))
        else:
            try:
                require_files(stage_assets(stage, settings["language"]))
                changes = run_worker(folder, state, stage, audio, tmp / f"{stage}.json", fallback)
                stages[stage] = dict(status="completed", seconds=changes.pop("worker_seconds"),
                                     peak_bytes=changes.pop("worker_peak_bytes"))
                execution = result.get("stage_execution",{}) | changes.pop("stage_execution",{})
                next_result = result | changes | {"stage_execution":execution}
                if stage=="align" and "speaker_turns" in result:
                    from selection import speaker_for
                    for seg in next_result["segments"]:
                        seg["speaker"] = speaker_for(result["speaker_turns"],seg["start_ms"],seg["end_ms"])
                        for unit in seg.get("units",[]):
                            unit["speaker"] = (speaker_for(result["speaker_turns"],unit["start_ms"],unit["end_ms"])
                                               if unit["time_source"]=="aligned" else None)
                checkpoint(folder, state, next_result, stage)
                result = next_result
            except Problem as exc:
                error = dict(stage=stage, **exc.info)
                errors.append(error)
                stages[stage] = dict(status="failed", error=error)
                if exc.info["code"] == "GPU_CLEANUP_PENDING":
                    save(folder, state, optional_stages=stages)
                    raise
        save(folder, state, optional_stages=stages)
    return result, errors


def run_stages(folder, state, fallback=None):
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="work-", dir=folder) as tmp:
        tmp = Path(tmp)
        check_cancel()
        source=state["source"]
        if "media_origin" in source and "media_offset_ms" not in source:
            save(folder,state,stage="media_clock")
            source=source | {"media_offset_ms":media_offset(source,source["media_origin"])}
            save(folder,state,source=source,stage="decode")
        pcm = state.get("decoded")
        binding=dict(input_sha256=state["input_sha256"],track=state["source"]["track"],
                     ffmpeg=state["environment"]["versions"]["ffmpeg"])
        if pcm:
            if pcm.get("binding") != binding:
                raise conflict("identity", "변환 음원과 원음·트랙·실행 환경이 일치하지 않습니다.")
            audio, duration = verified(pcm["path"], pcm["sha256"]), pcm["duration_ms"]
        else:
            audio = tmp / "audio.wav"
            duration = decode(state["source"], audio)
            check_cancel()
            if checksum(state["source"]["path"])!=state["input_sha256"]:
                raise Problem("REQUEST_CONFLICT","변환 중 원음이 변경됐습니다.",5)
            dest = folder/f"audio-{state['attempt_id']}.wav"
            job_entry(dest)
            audio.replace(dest)
            audio = dest
            save(folder,state,decoded=dict(path=str(dest),duration_ms=duration,sha256=checksum(dest),binding=binding),
                 last_completed_stage=state.get("last_completed_stage") if state.get("revision_id") else "decode")
        if checksum(state["source"]["path"]) != state["input_sha256"]:
            raise Problem("REQUEST_CONFLICT", "처리 중 입력 파일의 내용이 달라졌습니다.", 5)
        if state.get("revision_id"):
            from quality import revision
            result = revision(state,state["revision_id"])
        else:
            result = run_worker(folder, state, "transcribe", audio, tmp / "asr.json")
            if result["duration_ms"] != duration:
                raise Problem("WORKER_FAILED", "작업 음성과 전사 결과의 길이가 다릅니다.", 3)
            checkpoint(folder, state, result, "transcribe")
        result, errors = optional_stages(folder, state, audio, result, tmp, fallback)
    save(folder, state, stage="export")
    check_cancel()
    formats = state["effective_settings"]["export"]
    if "srt" in formats and result.get("media_offset_ms",0) is None:
        formats=[fmt for fmt in formats if fmt!="srt"]
        errors.append(dict(stage="export",code="VIDEO_TIME_UNKNOWN",retryable=False,
                           message="영상 시간 대응이 불연속이어서 SRT를 제외하고 저장했습니다."))
    files = export_revision(folder, result, formats)
    with locked(folder/".lock"):
        check_cancel()
        save(folder, state, status="partial" if errors else "completed", stage="completed",
             last_completed_stage="export", error=errors[0] if errors else None, optional_errors=errors,
             files=state["files"] | files, processing_seconds=round(time.perf_counter()-started, 3))
    return state


def transcribe(args, *, origin=None):
    explicit = args.get("settings", {})
    resolve(explicit)
    from presets import select
    preset = select(args["preset"])["settings"] if "preset" in args else {}
    settings = resolve(preset | explicit)
    if type(args.get("validate_only", False)) is not bool:
        raise Problem("INVALID_INPUT", "validate_only는 참 또는 거짓이어야 합니다.")
    source = inspect_audio(args.get("input"), settings["audio_track"],map_clock=args.get("validate_only",False))
    job_id = job_uuid(args["job_id"]) if "job_id" in args else str(uuid4())
    if args.get("validate_only"):
        if "srt" in settings["export"] and source.get("media_offset_ms",0) is None:
            raise Problem("INVALID_INPUT","영상 시각 대응이 불명확합니다. SRT 선택을 해제하세요.")
        ensure_ready(environment(), settings["model"])
        if settings["device"] != "cpu":
            from compute import required_card
            required_card(settings["device"], settings["model"])
        from local_models import stage_assets, require_files
        for stage in ("align", "speakers"):
            if settings[stage] != "off":
                require_files(stage_assets(stage, settings["language"]))
                if settings.get(stage+"_device") == "amd-rocm":
                    from compute import stage_environment
                    stage_environment()
                elif settings.get(stage+"_device") == "nvidia-cuda":
                    from compute import required_card
                    required_card("nvidia-cuda", settings["model"])
        return dict(source=source, effective_settings=settings)
    digest = checksum(source["path"])
    signature = dict(source_path=source["path"], sha256=digest, track=source["track"], settings=settings)
    if origin:
        if digest != origin["input_sha256"]:
            raise Problem("REQUEST_CONFLICT","GPU 작업과 원음 해시가 다릅니다.",5)
        signature["fallback_from"] = origin
    folder = RUNS / job_id
    ordinary(RUNS)
    RUNS.mkdir(parents=True, exist_ok=True)
    ordinary(folder)
    folder.mkdir(exist_ok=True)
    with ExitStack() as lifetime:
        return register_and_run(folder, args, settings, source, signature, lifetime)


def register_and_run(folder, args, settings, source, signature, lifetime):
    with locked(folder / ".lock"):
        if (folder / "job.json").exists():
            state = existing(folder)
            previous = state["request"]
            previous = previous | {"settings": resolve(previous["settings"])}
            if previous != signature:
                raise Problem("REQUEST_CONFLICT", "같은 작업 번호에 다른 입력 또는 설정이 있습니다.", 5)
            if state.get("revision_id"):
                from quality import revision
                from outputs import verify_exports
                verify_exports(state["files"], revision(state, state["revision_id"]))
            return state
        env = environment()
        ensure_ready(env, settings["model"])
        model_info = read_json(MODELS / FOLDERS[settings["model"]] / "MODEL-SOURCE.json")
        lifetime.enter_context(locked(folder / ".owner"))
        state = dict(schema_version="4", settings_schema_version="3", preset=args.get("preset"), job_id=folder.name,
                     attempt_id=str(uuid4()),owner_pid=os.getpid(),
                     status="running", stage="decode", last_completed_stage="validate",
                     request=signature, source=source, input_sha256=signature["sha256"], engine_id="whisperx",
                     requested_settings=args.get("settings", {}), effective_settings=settings,
                     model_revision=model_info["revision"], environment=env, revision_id=None,
                     files={}, error=None)
        if "fallback_from" in signature:
            state["fallback_from"] = signature["fallback_from"]
        save(folder, state)
    return execute(folder,state)


def execute(folder,state,fallback=None):
    token = attempt_marker.set(folder/("cancel-"+state["attempt_id"]))
    try:
        contain_process_tree()
        return run_stages(folder, state, fallback)
    except Cancelled:
        save(folder,state,status="cancelled",error=None)
        return state
    except Exception as exc:
        problem = exc if isinstance(exc, Problem) else Problem("ARTIFACT_WRITE_FAILED" if
                    isinstance(exc, OSError) else "WORKER_FAILED", str(exc), 3)
        partial = bool(state["revision_id"])
        save(folder, state, status="partial" if partial else "failed",
             failure_exit_code=3 if partial else problem.exit_code,
             error={"stage": state["stage"]} | problem.info)
        return state
    finally:
        attempt_marker.reset(token)


def cancel(args):
    folder = RUNS/job_uuid(args.get("job_id"))
    attempt = job_uuid(args.get("attempt_id"))
    if not job_entry(folder).is_dir():
        raise Problem("INVALID_INPUT","작업을 찾을 수 없습니다.")
    with locked(folder/".lock"):
        state = existing(folder)
        if state.get("attempt_id")!=attempt:
            active=folder/f"retry-active-{attempt}.json"
            if active.is_file():
                with locked(folder/f".retry-owner-{attempt}",wait=False) as stopped:
                    if not stopped and read_json(active)["candidate_id"] not in state.get("candidates",{}):
                        (folder/("cancel-"+attempt)).touch()
                        return dict(job_id=state["job_id"],attempt_id=attempt,cancel_requested=True)
            raise Problem("REQUEST_CONFLICT","이미 다른 실행 시도가 시작됐습니다.",5)
        if state["status"]=="running":
            (folder/("cancel-"+attempt)).touch()
        return state | {"cancel_requested":state["status"]=="running"}


def resume(args, *, cpu_stage=None):
    folder = RUNS/job_uuid(args.get("job_id"))
    if not job_entry(folder).is_dir():
        raise Problem("INVALID_INPUT","작업을 찾을 수 없습니다.")
    with ExitStack() as lifetime:
        with locked(folder/".lock"):
            state = existing(folder)
            fallback = None
            if cpu_stage is not None:
                previous = state.get("optional_stages", {}).get(cpu_stage, {})
                outstanding = cpu_stage not in state.get("checkpoints", {})
                interrupted = state["status"] in ("interrupted","cancelled") and state["stage"] == cpu_stage
                if (state["status"] == "running" or not state.get("revision_id") or not outstanding
                        or state["effective_settings"].get(cpu_stage+"_device") not in ("amd-rocm","nvidia-cuda")
                        or not (previous.get("status") == "failed" or interrupted)):
                    raise Problem("REQUEST_CONFLICT","완료되지 않은 GPU 선택 단계의 실패·중단 기록을 확인하세요.",5)
                fallback = dict(stage=cpu_stage, attempt_id=state["attempt_id"], requested_device=state["effective_settings"][cpu_stage+"_device"],
                                reason=(previous.get("error") or state.get("error") or {}).get("code",state["status"]),
                                previous_error=previous.get("error") or state.get("error"))
            if state["status"] in ("running","completed"):
                return state
            if any(state["effective_settings"].get(k) in ("amd-rocm","nvidia-cuda") for k in ("device","align_device","speakers_device")):
                from gpu_process import require_idle
                require_idle(folder)
            settings = resolve(state["request"]["settings"])
            if settings!=resolve(state["effective_settings"]) or state.get("edit_requests"):
                raise Problem("REQUEST_CONFLICT","변경된 설정이나 편집판 위에서 재개할 수 없습니다.",5)
            path = args.get("input",state["source"]["path"])
            source = inspect_audio(path, state["source"]["track"],map_clock=False)
            if checksum(source["path"])!=state["input_sha256"] or source["track"]!=state["request"]["track"]:
                raise Problem("REQUEST_CONFLICT","원래 작업과 같은 내용과 트랙의 파일을 선택하세요.",5)
            if "media_offset_ms" in state["source"]:
                source["media_offset_ms"]=state["source"]["media_offset_ms"]
            env = environment()
            ensure_ready(env,settings["model"])
            model = read_json(MODELS/FOLDERS[settings["model"]]/"MODEL-SOURCE.json")
            if state["environment"]["versions"]!=env["versions"] or model["revision"]!=state["model_revision"]:
                raise Problem("REQUEST_CONFLICT","기록된 모델 또는 실행 환경 버전과 다릅니다.",5)
            from quality import revision
            for stage,item in state.get("checkpoints",{}).items():
                data = revision(state,item["revision_id"])
                if data["input_sha256"]!=state["input_sha256"] or resolve(data["settings"])!=settings:
                    raise Problem("REVISION_CONFLICT","완료 단계의 입력 또는 설정이 다릅니다.",5)
                if stage=="align":
                    from local_models import alignment_version
                    if alignment_version(settings["language"])!=data["alignment_revision"]:
                        raise Problem("REVISION_CONFLICT","기록된 정렬 모델 버전과 다릅니다.",5)
                if stage=="speakers":
                    from local_models import SPEAKER_FOLDER
                    from runtime import BASE
                    versions=read_json(BASE/"결과/검증 부품 기록.json")
                    if versions[SPEAKER_FOLDER.name]["revision"]!=data["speaker_revision"]:
                        raise Problem("REVISION_CONFLICT","기록된 화자 모델 버전과 다릅니다.",5)
            lifetime.enter_context(locked(folder/".owner"))
            extra = {"stage_retries": [*state.get("stage_retries", []), fallback]} if fallback else {}
            save(folder,state,**extra,status="running",stage="decode",attempt_id=str(uuid4()),owner_pid=os.getpid(),error=None,source=source)
        return execute(folder,state,fallback)


def cpu_retry_job_id(attempt_id):
    from uuid import uuid5
    return str(uuid5(UUID(attempt_id), "retry-cpu"))


def retry_cpu(args):
    if "stage" in args:
        if args["stage"] not in ("align", "speakers", "transcribe"):
            raise Problem("INVALID_INPUT", "CPU 재시도 단계를 확인하세요.")
        if args["stage"] != "transcribe":
            return resume(args, cpu_stage=args["stage"])
    from gpu_process import require_idle
    folder = RUNS/job_uuid(args.get("job_id"))
    if not job_entry(folder).is_dir():
        raise Problem("INVALID_INPUT","원래 GPU 작업을 확인하세요.")
    with locked(folder/".lock"):
        existing(folder)
    with locked(folder/".owner",wait=False) as free:
        if not free:
            raise Problem("REQUEST_CONFLICT","원래 작업이 아직 실행 중입니다.",5)
        require_idle(folder)
        with locked(folder/".lock"):
            state = read_record(folder)
            error = state.get("error") or {}
            if state["effective_settings"]["device"] not in ("amd-rocm","nvidia-cuda") or state["status"] not in ("failed","interrupted") or state["stage"] != "transcribe":
                raise Problem("REQUEST_CONFLICT","실패한 GPU 전사 작업만 CPU로 다시 실행할 수 있습니다.",5)
            origin = dict(job_id=folder.name, attempt_id=state["attempt_id"],input_sha256=state["input_sha256"],
                          requested_device=state["effective_settings"]["device"], reason=error.get("code"))
            settings = state["effective_settings"] | {"device":"cpu","compute_type":"int8"}
            target = cpu_retry_job_id(state["attempt_id"])
            path = args.get("input",state["source"]["path"])
        return transcribe(dict(input=path,settings=settings,job_id=target),origin=origin)
