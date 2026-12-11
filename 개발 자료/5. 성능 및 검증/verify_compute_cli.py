"""Opt-in Windows hardware check. Use the CPU environment's Python to run this file."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import uuid4


def verify(components, rocm):
    root = Path(__file__).resolve().parents[2]
    cli = root/"완성품/프로그램/cli.py"
    fixture = Path(__file__).parent/"시험 자료/02-한국어-두화자.wav"
    directory = Path(tempfile.mkdtemp(prefix="local-transcribe-compute-"))
    print("Test directory:",directory,flush=True)
    env = os.environ | {"LOCAL_TRANSCRIBE_COMPONENTS":str(components.resolve()),
                        "LOCAL_TRANSCRIBE_ROCM_ENV":str(rocm.resolve()),"LOCAL_TRANSCRIBE_RUNS":str(directory)}

    def call(command, args, **override):
        proc = subprocess.run([sys.executable,"-B","-X","utf8",str(cli),command,"-"],
                              input=json.dumps(args).encode(),capture_output=True,env=env|override)
        reply = json.loads(proc.stdout)
        print(command,reply["status"],(reply.get("error") or {}).get("code"),flush=True)
        return reply

    devices = call("devices",{"test":True})["devices"]
    assert devices["amd-rocm"]["ready"] and not devices["nvidia-cuda"]["ready"]
    request = dict(input=str(fixture),settings={"device":"amd-rocm","align":"word","speakers":2})
    state = call("transcribe",request)
    assert state["status"] == "completed"
    current = Path(state["files"]["json"])
    execution = json.loads(current.read_bytes())["stage_execution"]
    assert execution["transcribe"]["actual_precision"] == "float16"
    assert execution["align"]["actual_device"] == execution["speakers"]["actual_device"] == "cpu"
    candidate = call("retry-segment",dict(job_id=state["job_id"],expected_revision_id=state["revision_id"],
                     start_ms=18000,end_ms=27500,candidate_id=str(uuid4())))["candidate"]
    assert candidate["compute_type"] == candidate["execution"]["actual_precision"] == "float16"
    assert hashlib.sha256(current.read_bytes()).hexdigest() == state["result_sha256"]

    missing = {"LOCAL_TRANSCRIBE_ROCM_ENV":str(directory/"missing")}
    failed = call("transcribe",dict(input=str(fixture),settings={"device":"amd-rocm"}),**missing)
    assert failed["status"]=="failed" and failed["error"]["code"]=="GPU_COMPONENT_MISSING"
    manifest = directory/failed["job_id"]/"job.json"
    original = manifest.read_bytes()
    recovered = call("retry-cpu",{"job_id":failed["job_id"]},**missing)
    assert recovered["status"]=="completed" and recovered["fallback_from"]["job_id"]==failed["job_id"]
    assert manifest.read_bytes()==original


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--components",required=True,type=Path)
    parser.add_argument("--rocm",required=True,type=Path)
    args=parser.parse_args()
    verify(args.components,args.rocm)
