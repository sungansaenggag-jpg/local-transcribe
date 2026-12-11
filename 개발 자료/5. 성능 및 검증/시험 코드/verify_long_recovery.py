"""Cancel long ASR, interrupt its resumed speaker stage, and verify the restored publication."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from uuid import uuid4

from job_artifacts import read_record
from outputs import checksum
from runtime import APP, RUNS
from verify_stage1 import invoke
from verify_recovery import processes


def launch(command, request):
    p = subprocess.Popen([sys.executable, str(APP/"cli.py"), command, "-"], stdin=subprocess.PIPE,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    p.stdin.write(json.dumps(request).encode())
    p.stdin.close()
    return p


def underway(proc, job, stage, dwell):
    deadline = time.monotonic()+1800
    while time.monotonic() < deadline:
        path = RUNS / job / "job.json"
        if path.exists():
            state = read_record(path.parent)
            tree = processes()
            children = [pid for pid,parent in tree.items() if parent == state["owner_pid"]]
            if state["stage"] == stage and children:
                time.sleep(dwell)
                state = read_record(path.parent)
                if state["stage"] == stage and proc.poll() is None:
                    return state, children
        assert proc.poll() is None, (stage, proc.returncode)
        time.sleep(.3)
    raise TimeoutError(stage)


def main():
    job = str(uuid4())
    path = APP / "checks/endurance/ko-62m.wav"
    p = launch("transcribe", dict(job_id=job,input=str(path),settings=dict(speakers="auto")))
    first, children = underway(p, job, "transcribe", 25)
    stopped = time.monotonic()
    invoke("cancel", dict(job_id=job, attempt_id=first["attempt_id"]))
    p.wait(30)
    latency = time.monotonic()-stopped
    wait_children(children)
    assert invoke("status",dict(job_id=job))["status"] == "cancelled"
    resumed = time.monotonic()
    p = launch("resume", dict(job_id=job))
    second, children = underway(p, job, "speakers", 10)
    assert first["decoded"] == second["decoded"]
    checkpoint = second["checkpoints"]["transcribe"]
    # Kill only the owner whose parent is our own disposable test launcher.
    assert second["owner_pid"] == p.pid or processes().get(second["owner_pid"]) == p.pid
    reached_speakers = time.monotonic()-resumed
    stopped = time.monotonic()
    os.kill(second["owner_pid"], signal.SIGTERM)
    p.wait(30)
    assert invoke("status", dict(job_id=job))["status"] == "interrupted"
    wait_children(children)
    crash_cleanup = time.monotonic()-stopped
    assert checksum(checkpoint["json"]) == checkpoint["sha256"]
    resumed = time.monotonic()
    done = invoke("resume", dict(job_id=job))
    assert done["status"] == "completed" and done["checkpoints"]["transcribe"] == checkpoint
    assert done["decoded"] == first["decoded"] and done["optional_stages"]["speakers"]["status"] == "completed"
    assert all(Path(f).is_file() for f in done["files"].values())
    baseline = json.loads((APP/"checks/endurance/62-t.json").read_bytes())
    base_state = read_record(RUNS/baseline["job"])
    draft = json.loads(Path(checkpoint["json"]).read_bytes())
    assert draft["segments"] == json.loads(Path(base_state["files"]["json"]).read_bytes())["segments"]
    final = json.loads(Path(done["files"]["json"]).read_bytes())
    assert final["speaker_turns"] and not final["alignment_language"]
    assert [s["text"] for s in final["segments"]] == [s["text"] for s in draft["segments"]]
    row = dict(job=job, cancellation_seconds=round(latency,3), input_sha256=done["input_sha256"],
               minutes=62, stage_interrupted="speakers", optional=done["optional_stages"],
               matches_reference_run=baseline["job"], asr_seconds=draft["worker_seconds"],asr_peak_bytes=draft["worker_peak_bytes"],
               first_resume_until_interruption_s=round(reached_speakers,3), crash_cleanup_s=round(crash_cleanup,3),
               checkpoint_resume_to_completion_s=round(time.monotonic()-resumed,3),
               decoded=done["decoded"]["sha256"], preserved_asr=checkpoint["sha256"], status=done["status"],
               attempts=[x["attempt_id"] for x in (first,second,done)], files=list(done["files"]))
    (APP/"checks/endurance/recovery.json").write_text(json.dumps(row,indent=2), "utf-8")
    print(row, flush=True)


def wait_children(children):
    deadline = time.monotonic()+10
    while set(children).intersection(processes()):
        if time.monotonic() >= deadline:
            raise AssertionError("Test worker still present")
        time.sleep(.1)


if __name__ == "__main__":
    main()
