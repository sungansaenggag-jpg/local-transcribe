"""Create immutable proposals. Only a separate explicit action can change a result."""
import json
from contextlib import contextmanager
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
import sys
import tempfile
import time
from uuid import uuid4

from audio_input import decode
from execution import Cancelled,attempt_marker,check_cancel,contain_process_tree
from jobs import existing, job_uuid, read_json, save
from job_artifacts import verified_json, job_entry
from locking import locked
from outputs import checksum, json_bytes, publish
from quality import candidate_review, job_folder, revision
from runtime import APP, FOLDERS, MODELS, Problem, ensure_ready, environment
from selection import compare

MAX_CENTER_MS = 30000
PADDING_MS = 500


def retry_vad_missing():
    try:
        assets = Path(distribution("faster-whisper").locate_file("faster_whisper/assets"))
    except PackageNotFoundError:
        return ["faster-whisper"]
    names = ("silero_encoder_v5.onnx", "silero_decoder_v5.onnx")
    return [str(assets/name) for name in names if not (assets/name).is_file()]


def check_head(state, expected):
    if state["status"] == "running":
        raise Problem("REQUEST_CONFLICT", "작업 완료 후 다시 요청하세요.", 5)
    if not expected or expected != state.get("revision_id"):
        raise Problem("REVISION_CONFLICT", "현재 결과판과 요청한 기준 판이 다릅니다.", 5)


def load_candidate(state, candidate_id):
    item = state.get("candidates", {}).get(candidate_id)
    if not item:
        raise Problem("INVALID_INPUT", "이 작업에 등록된 후보 번호를 지정하세요.")
    return verified_json(item["path"], item["sha256"], candidate_id=candidate_id,
                         job_id=state["job_id"], input_sha256=state["input_sha256"])


def parameters(args, state):
    a,b = args.get("start_ms"),args.get("end_ms")
    if type(a) is not int or type(b) is not int or not 0 <= a < b or b-a > MAX_CENTER_MS:
        raise Problem("INVALID_INPUT", "중심 범위는 1~30000 ms이며 정수 시작·끝 시각이 필요합니다.")
    model = args.get("model",state["effective_settings"]["model"])
    vad = args.get("vad","on")
    if not isinstance(model,str) or model not in FOLDERS or vad not in ("on","off"):
        raise Problem("UNSUPPORTED_OPTION", "로컬 모델과 VAD 허용값을 확인하세요.",
                      models=list(FOLDERS), vad=["on","off"])
    request = dict(expected_revision_id=args.get("expected_revision_id"),start_ms=a,end_ms=b,model=model,vad=vad)
    if "device" in args:
        from runtime import resolve
        request["device"] = resolve({"device":args["device"],"model":model})["device"]
    return request


@contextmanager
def retry_attempt(folder,attempt,cid):
    active=folder/f"retry-active-{attempt}.json"
    with locked(folder/f".retry-owner-{attempt}",wait=False) as acquired:
        if not acquired:
            raise Problem("REQUEST_CONFLICT","이 실행 번호가 사용 중입니다.",5)
        with locked(folder/".lock"):
            if (folder/f"cancel-{attempt}").exists():
                raise Problem("REQUEST_CONFLICT","새 실행 시도 번호를 지정하세요.",5)
            publish(active,json_bytes({"candidate_id":cid}),replace=True)
        token=attempt_marker.set(folder/f"cancel-{attempt}")
        try:
            contain_process_tree()
            yield
        finally:
            attempt_marker.reset(token)
            with locked(folder/".lock"):
                active.unlink(missing_ok=True)


def retry(args):
    try:
        return build_candidate(args)
    except Cancelled:
        return dict(status="cancelled",candidate_id=args.get("candidate_id"))


def build_candidate(args):
    folder = job_folder(args.get("job_id"))
    cid = job_uuid(args.get("candidate_id"))
    attempt=job_uuid(args["attempt_id"]) if "attempt_id" in args else str(uuid4())
    with locked(folder / f".candidate-{cid}.lock"),retry_attempt(folder,attempt,cid):
        with locked(folder / ".lock"):
            state = existing(folder)
            request = parameters(args,state)
            if cid in state.get("candidates",{}):
                prior = load_candidate(state,cid)
                if request != prior["request"]:
                    raise Problem("REQUEST_CONFLICT", "같은 후보 번호의 요청 내용이 다릅니다.", 5)
                return dict(candidate=prior,candidate_quality=candidate_review(revision(state,request["expected_revision_id"]),prior))
            check_head(state,request["expected_revision_id"])
            data = revision(state,state["revision_id"])
        if request["end_ms"] > data["duration_ms"]:
            raise Problem("INVALID_INPUT", "선택 범위가 음원 길이를 벗어났습니다.")
        window = request | dict(read_start_ms=max(0,request["start_ms"]-PADDING_MS),
                                read_end_ms=min(data["duration_ms"],request["end_ms"]+PADDING_MS))
        model = request["model"]
        ensure_ready(environment(),model)
        if request["vad"] == "on" and (missing := retry_vad_missing()):
            raise Problem("MODEL_MISSING", "부분 전사 VAD 파일을 확인하세요.", 3, missing=missing)
        settings = state["effective_settings"] | {"model":model}
        from runtime import resolve
        if "device" in request:
            settings["device"] = request["device"]
            settings.pop("compute_type",None)
        settings = resolve(settings)
        source = Path(state["source"]["path"])
        if not source.is_file() or checksum(source)!=state["input_sha256"]:
            raise Problem("REQUEST_CONFLICT", "작업 당시 원음과 같은 파일이 필요합니다.", 5)
        started = time.perf_counter()
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            tmp = Path(tmp)
            audio, params, out = tmp/"clip.wav", tmp/"window.json", tmp/"out.json"
            actual_ms = decode(state["source"],audio,(window["read_start_ms"],window["read_end_ms"]))
            if actual_ms != window["read_end_ms"]-window["read_start_ms"] or checksum(source)!=state["input_sha256"]:
                raise Problem("REQUEST_CONFLICT", "원음 또는 선택 구간 길이가 달라졌습니다.", 5)
            params.write_bytes(json_bytes(window))
            cmd = [sys.executable,str(APP/"worker.py"),str(audio),str(out),json.dumps(settings),"retry",str(params)]
            with job_entry(folder/f"retry-{cid}.log").open("ab") as log:
                from compute import launch
                launch(folder,cmd,settings,"retry",out,log)
            result = read_json(out)
        execution = result["stage_execution"]["retry"]
        if execution["actual_device"] == "cpu" and state.get("fallback_from"):
            execution.update(cpu_fallback=True,fallback_from=state["fallback_from"])
        comparison = compare(data,result["segments"],window,cid)
        candidate = dict(schema_version="1", candidate_id=cid, job_id=state["job_id"],request=request,
                         input_sha256=state["input_sha256"],window=window,engine="faster-whisper/nonbatched",
                         model_revision=read_json(MODELS/FOLDERS[model]/"MODEL-SOURCE.json")["revision"],
                         engine_version=execution["versions"]["faster-whisper"], execution=execution,
                         cpu_threads=settings["threads"],compute_type=execution["actual_precision"],beam_size=5,temperature=0,
                         condition_on_previous_text=False,word_timestamps=True,
                         vad_method="bundled_silero" if request["vad"]=="on" else "off",
                         language=result["applied_language"],raw_segments=result["segments"],
                         seconds=round(time.perf_counter()-started,3),worker_peak_bytes=result["worker_peak_bytes"],
                         comparison=comparison)
        candidate["quality_at_creation"] = candidate_review(data,candidate)
        with locked(folder / ".lock"):
            state = existing(folder)
            check_head(state,request["expected_revision_id"])
            check_cancel()
            # Each attempt has its own immutable file until the manifest references it.
            path = folder/f"candidate-{cid}-{uuid4()}.json"
            publish(path,json_bytes(candidate))
            entry = dict(path=str(path),sha256=checksum(path),model=model,
                         start_ms=request["start_ms"],end_ms=request["end_ms"],vad=request["vad"])
            save(folder,state,candidates=state.get("candidates",{}) | {cid:entry})
        return dict(candidate=candidate,candidate_quality=candidate["quality_at_creation"])
