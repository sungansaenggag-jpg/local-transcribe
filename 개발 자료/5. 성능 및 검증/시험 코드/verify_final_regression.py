"""Rerun the existing CLI acceptance suites and compare their outputs to stage four."""
import json
from pathlib import Path
import subprocess
import sys
import time

from job_artifacts import read_record
from runtime import APP

OUT = APP/"checks/endurance"
SUITES = ["verify_stage1", "verify_stage2", "verify_stage3", "verify_jobs", "verify_optional_failure",
          "verify_video", "verify_storage", "verify_recovery"]


def read(path):
    return json.loads(path.read_bytes())


def segments(job):
    state = read_record(APP/"runs"/job)
    return read(Path(state["checkpoints"]["transcribe"]["json"]))["segments"]


def run(suite):
    glob = {"verify_stage1":"*/measurements.json", "verify_stage2":"stage2-*.json", "verify_stage3":"stage3-*.json"}
    checks = APP/"checks"
    before = set(checks.glob(glob[suite])) if suite in glob else set()
    start=time.monotonic()
    with (OUT/(suite+".log")).open("wb") as out:
        p = subprocess.run([sys.executable,"-X","utf8",str(APP/(suite+".py"))], stdout=out,stderr=subprocess.STDOUT)
    row = dict(suite=suite,seconds=round(time.monotonic()-start,2),exit_code=p.returncode)
    approved=read(APP/"4단계 측정값.json")
    if not p.returncode and suite in glob:
        after=set(checks.glob(glob[suite]))-before
        assert len(after)==1,after
        path=after.pop()
        row["details"]=str(path.relative_to(APP))
        fresh=read(path)
        if suite=="verify_stage1":
            old=approved["stage1"]
            assert [(x["input"],x["model"],x["errors"]) for x in fresh]==[(x["input"],x["model"],x["errors"]) for x in old]
            row["matching_error_counts"]=len(fresh)
        elif suite=="verify_stage2":
            old=approved["stage2"]
            assert len(fresh)==len(old)
            for a,b in zip(fresh,old,strict=True):
                assert a["settings"]==b["settings"] and segments(a["job_id"])==segments(b["job_id"])
            row["matching_asr_segments"]=len(fresh)
        else:
            for key, job in approved["stage3"]["baseline_jobs"].items():
                assert segments(job)==segments(fresh["baselines"][key]["job_id"])
            row.update(baselines=len(fresh["baselines"]), retries=len(fresh["retries"]), edits=list(fresh["cycles"]))
    (OUT/(suite+"-result.json")).write_text(json.dumps(row,indent=2),"utf-8")
    print(row,flush=True)
    return not p.returncode


if __name__=="__main__":
    failed=[]
    for suite in (sys.argv[1:] or SUITES):
        if suite not in SUITES:
            raise ValueError(suite)
        try:
            if not run(suite):
                failed.append(suite)
        except Exception as exc:
            print(suite,repr(exc),flush=True)
            failed.append(suite)
    sys.exit(bool(failed))
