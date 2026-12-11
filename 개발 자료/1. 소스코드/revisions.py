"""Publish an explicit edit or restoration. The manifest switches only after every file exists."""
from uuid import uuid4

from candidates import check_head, load_candidate
from jobs import existing, job_uuid, save
from locking import locked
from outputs import checksum, export_revision, json_bytes, publish
from quality import job_folder, revision
from runtime import Problem
from selection import original_selection


def apply_proposal(state, current, candidate_id):
    candidate = load_candidate(state,candidate_id)
    request = candidate["request"]
    if request["expected_revision_id"] != current["revision_id"]:
        raise Problem("REVISION_CONFLICT", "현재 판을 기준으로 생성한 후보가 아닙니다.", 5)
    comparison = candidate["comparison"]
    groups, problems = original_selection(current["segments"],request["start_ms"],request["end_ms"])
    blocks = sorted(set(problems+comparison["apply_blocks"]))
    if blocks:
        raise Problem("BOUNDARY_UNCERTAIN", "원음과 경계를 확인하고 범위를 다시 선택하세요.", 2, reasons=blocks)
    segments = groups["left"]+comparison["proposed"]+groups["right"]
    ids = [s["id"] for s in segments]
    if len(set(ids)) != len(ids):
        raise Problem("REVISION_CONFLICT", "구간 ID가 겹칩니다.", 5)
    return current | {"segments": segments}


def edit(args, action):
    folder = job_folder(args.get("job_id"))
    expected = job_uuid(args.get("expected_revision_id"))
    field = "candidate_id" if action == "apply-candidate" else "revision_id"
    target = job_uuid(args.get(field))
    key = f"{action}:{expected}:{target}"
    with locked(folder/".lock"):
        state = existing(folder)
        prior_action = state.get("edit_requests",{}).get(key)
        if prior_action:
            return dict(job_id=state["job_id"], revision_id=prior_action, current_revision_id=state["revision_id"],
                        replayed=True)
        check_head(state,expected)
        current = revision(state,expected)
        result = apply_proposal(state,current,target) if action == "apply-candidate" else revision(state,target)
        rev = str(uuid4())
        operation = dict(action=action, target=target, base_revision_id=expected)
        result = result | dict(schema_version="3", revision_id=rev, parent_revision_id=expected, operation=operation)
        path = folder/f"{rev}.json"
        publish(path,json_bytes(result))
        formats = [f for f in state["effective_settings"]["export"] if f!="srt" or result.get("media_offset_ms",0) is not None]
        files = {"json":str(path)} | export_revision(folder,result,formats)
        digest = checksum(path)
        history = state.get("checkpoints",{}).copy()
        if not any(item["revision_id"] == expected for item in history.values()):
            history["revision-"+expected] = dict(revision_id=expected,json=state["files"]["json"],
                                                sha256=state["result_sha256"])
        history["revision-"+rev] = dict(revision_id=rev,json=str(path),sha256=digest,files=files)
        notice = None if result["segments"] else ("NO_TRANSCRIPT" if result.get("speaker_turns") else "NO_SPEECH")
        save(folder,state,revision_id=rev,result_sha256=digest,files=files,checkpoints=history,notice=notice,
             edit_requests=state.get("edit_requests",{}) | {key:rev})
        return dict(job_id=state["job_id"],revision_id=rev,current_revision_id=rev,files=files,
                    operation=operation,replayed=False)
