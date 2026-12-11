"""Compare immutable stage revisions, selected audio, effective settings and human-readable exports."""
import json
from pathlib import Path
import sys

from job_artifacts import read_record
from outputs import checksum
from runtime import APP, RUNS

OUT = APP/"문서/8.7 최종 통합 검증/측정"


def read(path):
    return json.loads(path.read_bytes())


def compare(old, new):
    old_dir=RUNS/old
    if not old_dir.is_dir():
        old_dir=APP/"checks/재현/작업책상/프로그램/runs"/old
    jobs=[read_record(old_dir),read_record(RUNS/new)]
    rows=[]
    for stage in ("transcribe","align","speakers"):
        available=[stage in s["checkpoints"] for s in jobs]
        if all(available):
            paths=[Path(s["checkpoints"][stage]["json"]) for s in jobs]
            results=[read(p) for p in paths]
            keys=("input_sha256","track","engine_id","execution_path","model_revision","settings","duration_ms",
                  "applied_language","requested_language","detected_language","alignment_language",
                  "alignment_model","alignment_revision","unit_type","segments","speaker_turns","vad_evidence")
            equality={k:results[0].get(k)==results[1].get(k) and (k in results[0])==(k in results[1]) for k in keys}
            rows.append(dict(stage=stage,segments=len(results[1]["segments"]),
                             units=sum(len(s.get("units",[])) for s in results[1]["segments"]),
                             turns=len(results[1].get("speaker_turns",[])),
                             differences=[k for k,equal in equality.items() if not equal]))
        elif any(available):
            rows.append(dict(stage=stage,differences=["checkpoint missing from one job"]))
    latest=next(k for k in ("speakers","align","transcribe") if all(k in s["checkpoints"] for s in jobs))
    files={}
    for fmt in ("txt","md","srt"):
        paths=[Path(s["checkpoints"][latest]["json"]).with_suffix("."+fmt) for s in jobs]
        files[fmt]=all(p.is_file() for p in paths) and checksum(paths[0])==checksum(paths[1])
    return dict(old=old,new=new,old_status=jobs[0]["status"],new_status=jobs[1]["status"],
                settings_match=jobs[0]["effective_settings"]==jobs[1]["effective_settings"],
                stages=rows,outputs_at=latest,byte_equal=files)


def main(mode):
    if mode=="short":
        suite=read(APP/"checks/stage87/cli/verify_stage2-result.json")
        old=read(APP/"4단계 측정값.json")["stage2"]
        fresh=read(APP/suite["details"])
        pairs=[(a["job_id"],b["job_id"]) for a,b in zip(old,fresh,strict=True)]
    else:
        previous=read(APP/"5단계 측정값.json")
        old=(previous["gui_budget"]["job"] if mode=="30" else
             next(r["job_id"] for r in previous["memory_budget"] if r["input"]=="ko-62m.wav" and r["settings"]["align"]=="word"))
        pairs=[(old,read(OUT/(mode+"분 GUI 제한.json"))["job"])]
    rows=[compare(a,b) for a,b in pairs]
    (OUT/("결과 동등성 "+mode+".json")).write_text(json.dumps(rows,ensure_ascii=False,indent=2),"utf-8")
    for row in rows:
        print(row["old"],row["new"],row["byte_equal"],[s["differences"] for s in row["stages"]])
        assert row["settings_match"] and all(row["byte_equal"].values()) and all(not s["differences"] for s in row["stages"])


if __name__=="__main__":
    main(sys.argv[1])
