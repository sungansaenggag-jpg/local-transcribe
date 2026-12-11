"""Run the phase-three acceptance matrix on new, disposable local jobs."""
from collections import Counter
from pathlib import Path
from uuid import uuid4

from jobs import read_json
from outputs import checksum, json_bytes
from quality import review_result
from runtime import APP, BASE
from score import normalized, score
from verify_revision_cycle import verify_cycle
from verify_stage1 import DATA, invoke


CASES = {
    "repeat": ("03-한국어-모델비교.wav", {"align":"word"}),
    "repeat_large": ("03-한국어-모델비교.wav", {"align":"word", "model":"large-v3"}),
    "coffee": ("01-한국어-시간기준.wav", {"align":"word"}),
    "natural": ("06-한국어-숫자와고유명사.wav", {"align":"word"}),
    "silence": ("04-무음.wav", {}),
    "speakers": ("02-한국어-두화자.wav", {"align":"word", "speakers":2}),
}
# Fixed listening windows in milliseconds. References are used only by this benchmark.
WINDOWS = [
    ("repeat",18000,27500,"turbo","on"), ("repeat",18000,27500,"large-v3","off"),
    ("repeat",18000,27500,"large-v3","on"), ("repeat",27500,36067,"turbo","on"),
    ("coffee",32500,33750,"turbo","off"), ("coffee",28800,33750,"large-v3","off"),
    ("coffee",28264,33950,"turbo","on"), ("coffee",28264,33950,"large-v3","on"),
    ("coffee",29200,39000,"turbo","on"), ("natural",0,8100,"turbo","on"),
    ("natural",21500,36880,"turbo","off"), ("silence",0,6000,"turbo","on"),
    ("silence",0,6000,"turbo","off"),
]


def text_of(result):
    return " ".join(s["text"] for s in result["segments"])


def signals(review):
    return [signal for r in review["regions"] for signal in r["signals"]]


def archived_repetition():
    path = BASE/"결과/09-2-배치문맥/02-한국어-두화자.json"
    data = read_json(path)
    rows = [dict(id=str(i+1), text=r["text"], start_ms=round(1000*r["start"]), end_ms=round(1000*r["end"]))
            for i,r in enumerate(data["segments"])]
    flags = signals(review_result(dict(applied_language=data["language"], segments=rows)))
    assert any(f["detail"]=="character_run" for f in flags)
    return dict(file=path.name, sha256=checksum(path), signals=flags)


def score_and_restore(request, reference):
    base = request["expected_revision_id"]
    job = request["job_id"]
    args = dict(job_id=job,expected_revision_id=base,candidate_id=request["candidate_id"])
    first = invoke("status", {"job_id":job})
    hashes = {k:checksum(p) for k,p in first["files"].items()}
    applied = invoke("apply-candidate",args)
    result = read_json(Path(applied["files"]["json"]))
    rating = score(reference,text_of(result))
    restored = invoke("restore-revision",dict(job_id=job,expected_revision_id=applied["revision_id"],revision_id=base))
    recovered = read_json(Path(restored["files"]["json"]))
    assert recovered["segments"]==read_json(Path(first["files"]["json"]))["segments"]
    assert all(checksum(restored["files"][k])==hashes[k] for k in ("txt","md","srt"))
    return dict(applied=applied["revision_id"],restored=restored["revision_id"],score=rating)


def main():
    state, references, requests = {}, {}, []
    out = APP/"checks"/f"stage3-{uuid4()}.json"
    out.parent.mkdir(exist_ok=True)
    report = dict(baselines={},retries=[],cycles={},archive=archived_repetition())
    for key,(name,settings) in CASES.items():
        s = invoke("transcribe",dict(input=str(DATA/name),settings=settings))
        state[key] = s
        base = read_json(Path(s["files"]["json"]))
        ref = ((DATA/name).with_suffix(".txt").read_text("utf-8-sig") if key not in ("silence","natural")
               else read_json(DATA/"추가 한국어 기준.json")["reference"] if key=="natural" else "")
        references[key] = ref
        review = invoke("review",dict(job_id=s["job_id"]))
        flags = signals(review)
        if key in ("repeat","repeat_large","speakers"):
            assert any(f["reason"]=="speech_gap" and 18233 < f["end_ms"] and f["start_ms"] < 27114 for f in flags)
        if key=="speakers":
            assert {"pyannote_vad","community1"}==set(review["sources"])
        if key=="coffee":
            assert any(f["detail"]=="long_unit" and f["start_ms"]<33252 and f["end_ms"]>32817 for f in flags)
        if key=="silence":
            assert text_of(base)=="" and not flags
        peaks = [v["peak_bytes"] for v in s["optional_stages"].values() if "peak_bytes" in v]
        groups = base["vad_evidence"]["groups"]
        report["baselines"][key] = dict(input=name,sha256=s["input_sha256"],job_id=s["job_id"],
            revision_id=s["revision_id"],settings=s["requested_settings"],duration_ms=base["duration_ms"],
            asr_worker_seconds=base["worker_seconds"],asr_peak_mib=round(base["worker_peak_bytes"]/2**20,1),
            processing_seconds=s["processing_seconds"],max_stage_mib=round(max([base["worker_peak_bytes"]]+peaks)/2**20,1),
            text=text_of(base),score=score(ref,text_of(base)) if ref else None,groups=len(groups),
            speech_spans=sum(len(g["speech"]) for g in groups),sources=review["sources"],signals=flags)
        print("baseline",key,flush=True)
        out.write_bytes(json_bytes(report))
    for key,a,b,model,vad in WINDOWS:
        s = state[key]
        req = dict(job_id=s["job_id"],expected_revision_id=s["revision_id"],candidate_id=str(uuid4()),
                   start_ms=a,end_ms=b,model=model,vad=vad)
        requests.append(req)
        decoded = invoke("retry-segment",req)
        c = decoded["candidate"]
        diff = c["comparison"]
        assert invoke("status",dict(job_id=s["job_id"]))["revision_id"]==s["revision_id"]
        assert all(a<=u["start_ms"]<u["end_ms"]<=b for row in diff["proposed"] for u in row["units"])
        terms = [u for row in diff["proposed"] for u in row["units"] if u["text"]=="커피"]
        report["retries"].append(dict(case=key,request=req,window=c["window"],raw=text_of({"segments":c["raw_segments"]}),
            before=diff["before"],after=diff["after"],blocks=diff["apply_blocks"],neighbors=diff["neighbors"],
            reasons=dict(Counter(f["reason"] for f in signals(decoded["candidate_quality"]))),coffee_units=terms,
            seconds=c["seconds"],peak_mib=round(c["worker_peak_bytes"]/2**20,1)))
        print("retry",key,a,b,model,vad,flush=True)
        out.write_bytes(json_bytes(report))
    retries = report["retries"]
    reference_turn = read_json(DATA/"시험 음성 기준.json")["benchmark"]["turns"][2]["text"]
    assert all(normalized(r["after"])==normalized(reference_turn) and not r["blocks"] for r in retries[:3])
    assert retries[4]["blocks"] and "커피" in retries[4]["raw"]
    assert not retries[11]["after"]
    if retries[12]["after"]:
        assert "weak_audio_support" in retries[12]["reasons"]
    blocked = {k:requests[4][k] for k in ("job_id","expected_revision_id","candidate_id")}
    assert invoke("apply-candidate",blocked,2)["error"]["code"]=="BOUNDARY_UNCERTAIN"
    bad = requests[0] | dict(candidate_id=str(uuid4()),end_ms=100000)
    assert invoke("retry-segment",bad,2)["error"]["code"]=="INVALID_INPUT"
    bad |= dict(start_ms=35000,end_ms=36100)
    assert invoke("retry-segment",bad,2)["error"]["code"]=="INVALID_INPUT"
    cycle = verify_cycle(requests[0],requests[1])
    edited = invoke("export",dict(job_id=state["repeat"]["job_id"],revision_id=cycle["applied"]))
    cycle["score"] = score(references["repeat"],text_of(read_json(Path(edited["files"]["json"]))))
    report["cycles"]["repeat"] = cycle
    for key,i in (("coffee",8),("natural",10)):
        report["cycles"][key] = score_and_restore(requests[i],references[key])
    assert report["cycles"]["repeat"]["score"]["errors"]==report["cycles"]["coffee"]["score"]["errors"]==0
    assert report["cycles"]["natural"]["score"]["errors"]>report["baselines"]["natural"]["score"]["errors"]
    out.write_bytes(json_bytes(report))
    print("PASS",out,flush=True)


if __name__ == "__main__":
    main()
