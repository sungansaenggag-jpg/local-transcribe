"""Verify approval, conflicts, historical exports and restoration on disposable test jobs."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

from outputs import checksum
from runtime import APP
from verify_stage1 import invoke


def call(code, req):
    p=subprocess.run([sys.executable,str(APP/"cli.py"),code,"-"],input=json.dumps(req).encode(),capture_output=True)
    return p.returncode,json.loads(p.stdout)


def verify_cycle(request, alternative):
    job, base = request["job_id"], request["expected_revision_id"]
    first = invoke("status",dict(job_id=job))
    before = json.loads(Path(first["files"]["json"]).read_bytes())
    files = {k:checksum(Path(p)) for k,p in first["files"].items()}
    proposal = invoke("retry-segment",request)["candidate"]
    assert invoke("retry-segment",request|{"end_ms":request["end_ms"]-1},5)["error"]["code"]=="REQUEST_CONFLICT"
    assert first["revision_id"]==base and not proposal["comparison"]["apply_blocks"]
    assert invoke("status",dict(job_id=job))["revision_id"]==base
    assert files=={k:checksum(Path(p)) for k,p in first["files"].items()}
    applies=[dict(job_id=job,expected_revision_id=base,candidate_id=r["candidate_id"])
             for r in (request,alternative)]
    with ThreadPoolExecutor(2) as pool:
        outcomes=list(pool.map(lambda r:call("apply-candidate",r),applies))
    assert sorted(code for code,_ in outcomes)==[0,5],outcomes
    win=0 if outcomes[0][0]==0 else 1
    applied=outcomes[win][1]
    edited=json.loads(Path(applied["files"]["json"]).read_bytes())
    assert edited["parent_revision_id"]==base
    a,b=request["start_ms"],request["end_ms"]
    def outside(result):
        return [s for s in result["segments"] if s["end_ms"]<=a or s["start_ms"]>=b]
    assert outside(before)==outside(edited)
    assert len(edited["segments"])>len(before["segments"])
    assert all(Path(p).is_file() for p in applied["files"].values())
    assert invoke("apply-candidate",applies[win])["replayed"]
    restore=dict(job_id=job,expected_revision_id=applied["revision_id"],revision_id=base)
    restored=invoke("restore-revision",restore)
    after=json.loads(Path(restored["files"]["json"]).read_bytes())
    assert after["segments"]==before["segments"] and after["parent_revision_id"]==applied["revision_id"]
    for k in ("txt","md","srt"):
        assert checksum(Path(restored["files"][k]))==files[k]
    assert invoke("apply-candidate",applies[win])["current_revision_id"]==restored["revision_id"]
    assert invoke("restore-revision",restore)["replayed"]
    for rev in (base,applied["revision_id"],restored["revision_id"]):
        assert invoke("export",dict(job_id=job,revision_id=rev))["revision_id"]==rev
    return dict(original=base,applied=applied["revision_id"],restored=restored["revision_id"],
                outside_segments_preserved=len(outside(before)),race_exit_codes=sorted(c for c,_ in outcomes))
