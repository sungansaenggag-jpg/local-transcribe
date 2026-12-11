"""Repeat the six long trials serially and compare them with the first measurements."""
import json
from pathlib import Path
from statistics import median

from job_artifacts import read_record
from runtime import APP
from verify_endurance import OUT, measure


def read(path):
    return json.loads(path.read_bytes())


def transcript(row):
    state = read_record(APP / "runs" / row["job"])
    return read(Path(state["files"]["json"]))


def summary(tag, rows):
    base = rows[0]
    reference = transcript(base)
    times = [row["elapsed_s"] for row in rows]
    peaks = {"asr": [row["peak_asr_bytes"] for row in rows]}
    for stage in ("align", "speakers"):
        if base["optional"][stage]["status"] == "completed":
            peaks[stage] = [row["optional"][stage]["peak_bytes"] for row in rows]
    results = [transcript(row) for row in rows]
    assert all(row["status"] == "completed" and row["settings"] == base["settings"]
               and row["minutes"] == base["minutes"] and row["input_sha256"] == base["input_sha256"]
               and len(row["files"]) == 4 for row in rows), tag
    assert len(set(row["job"] for row in rows)) == len(rows)
    return dict(jobs=[row["job"] for row in rows], seconds=times, median_s=median(times),
                rtf=round(median(times)/(60*base["minutes"]), 4),
                median_peak_ws_bytes={key:median(value) for key,value in peaks.items()},
                peak_ws_bytes=peaks, errors=[row["errors"] for row in rows],
                same_segments=all(r["segments"]==reference["segments"] for r in results),
                same_speaker_turns=all(r.get("speaker_turns")==reference.get("speaker_turns") for r in results))


def main():
    tags = ["30-t","30-l","62-t","62-l","30-full","62-full"]
    for cycle, order in [(2, ["30-l","30-t","62-l","62-t","62-full","30-full"]), (3, tags)]:
        for tag in order:
            base = read(OUT/(tag+".json"))
            label = f"repeat-{cycle}-{tag}"
            if not (OUT/(label+".json")).exists():
                measure(base["minutes"], **base["settings"], tag=label)
            rows = [base] + [read(OUT/f"repeat-{n}-{tag}.json") for n in range(2, cycle+1)]
            print(tag, summary(tag,rows), flush=True)
    result = {tag:summary(tag,[read(OUT/(name+".json")) for name in
                               (tag,"repeat-2-"+tag,"repeat-3-"+tag)]) for tag in tags}
    (OUT/"repeats-summary.json").write_text(json.dumps(result,indent=2), "utf-8")


if __name__ == "__main__":
    main()
