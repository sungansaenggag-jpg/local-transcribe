"""Read jobs and create short previews from the exact audio stream used for transcription."""
from pathlib import Path
import tempfile

from audio_input import decode,inspect_audio
from jobs import existing,save
from job_artifacts import job_entry, ordinary
from locking import locked
from outputs import checksum,publish
from quality import job_folder,revision,review_result
from runtime import RUNS,Problem


def job_list():
    items=[]
    ordinary(RUNS)
    if not RUNS.is_dir():
        return {"jobs": items}
    for folder in RUNS.iterdir():
        try:
            path = job_entry(folder / "job.json")
            if not folder.is_dir() or not path.is_file():
                continue
            with locked(path.parent/".lock"):
                state=existing(path.parent)
            items.append((path.stat().st_mtime, dict(job_id=state["job_id"],name=Path(state["source"]["path"]).name,
                              status=state["status"],stage=state["stage"],error_stage=(state.get("error") or {}).get("stage"),
                              model=state["effective_settings"]["model"])))
        except (OSError,KeyError,ValueError,Problem):
            continue
    return {"jobs":[row for _, row in sorted(items, key=lambda item:item[0], reverse=True)]}


def reconnect(args):
    """Rebind only the access path. Preserve request identity, output revisions and track clock."""
    folder=job_folder(args.get("job_id"))
    def check(state):
        if state["status"]=="running" or state["source"]["path"]!=args.get("expected_path"):
            raise Problem("REQUEST_CONFLICT","작업이나 원음 경로가 바뀌었습니다. 다시 열어 확인하세요.",5)
    with locked(folder/".lock"):
        original=existing(folder)
        check(original)
    audio=inspect_audio(args.get("input"),original["source"]["track"],map_clock=False)
    path=Path(audio["path"])
    def identity():
        st=path.stat()
        return st.st_ino,st.st_size,st.st_mtime_ns
    before=identity()
    if checksum(path)!=original["input_sha256"] or audio["track"]!=original["source"]["track"]:
        raise Problem("REQUEST_CONFLICT","원래 작업과 같은 내용과 트랙의 파일을 선택하세요.",5)
    with locked(folder/".lock"):
        state=existing(folder)
        check(state)
        if identity()!=before:
            raise Problem("REQUEST_CONFLICT","확인하는 동안 원음 파일이 바뀌었습니다.",5)
        save(folder,state,source=state["source"] | {"path":str(path)})
    return state


def view(args):
    folder=job_folder(args.get("job_id"))
    with locked(folder/".lock"):
        state=existing(folder)
        result=revision(state,args.get("revision_id",state.get("revision_id")))
    return dict(result=result,quality=review_result(result))


def execution_info(args):
    folder = job_folder(args.get("job_id"))
    with locked(folder/".lock"):
        state = existing(folder)
        rev = args.get("revision_id", state.get("revision_id"))
        result = revision(state, rev)
    fields = ("requested_device", "actual_device", "physical_device", "backend",
              "requested_precision", "actual_precision", "model", "model_revision",
              "cpu_fallback", "fallback_reason", "gpu_forwards")
    stages = {stage: {key: record[key] for key in fields if key in record}
              for stage, record in result.get("stage_execution", {}).items()
              if isinstance(record, dict)}
    for stage, values in stages.items():
        origin = result["stage_execution"][stage].get("fallback_from")
        if isinstance(origin, dict):
            values["fallback_reason"] = origin.get("reason")
            values["fallback_from"] = {key: origin[key] for key in
                                       ("job_id","attempt_id","requested_device","reason") if key in origin}
    return dict(job_id=state["job_id"], revision_id=rev, stage_execution=stages)


def preview(args):
    folder=job_folder(args.get("job_id"))
    with locked(folder/".lock"):
        state=existing(folder)
        result=revision(state,args.get("revision_id",state.get("revision_id")))
    a,b=args.get("start_ms"),args.get("end_ms")
    if type(a) is not int or type(b) is not int or not 0<=a<b<=result["duration_ms"] or b-a>30000:
        raise Problem("INVALID_INPUT","재생할 구간은 원음 안에서 최대 30초입니다.")
    source=state["source"]
    if not Path(source["path"]).is_file() or checksum(source["path"])!=state["input_sha256"]:
        raise Problem("REQUEST_CONFLICT","작업 당시와 같은 원음을 연결하세요.",5)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        audio=Path(tmp)/"preview.wav"
        duration=decode(source,audio,(a,b))
        if duration!=b-a or checksum(source["path"])!=state["input_sha256"]:
            raise Problem("REQUEST_CONFLICT","재생 구간의 길이 또는 원음이 달라졌습니다.",5)
        destination=folder/f"preview-{a}-{b}.wav"
        publish(destination,audio.read_bytes())
    return dict(path=str(destination),start_ms=a,end_ms=b,track=source["track"])
