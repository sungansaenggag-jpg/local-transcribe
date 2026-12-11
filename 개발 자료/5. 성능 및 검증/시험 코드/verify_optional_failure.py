"""Exercise real workers with isolated missing-input faults. The model store stays read-only."""
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import cli
import jobs
from outputs import checksum
from runtime import APP, BASE
from verify_stage1 import invoke


def fault_child(fault):
    original = jobs.run_worker
    # The first fault is detected by preflight. The second runs a real child that cannot read its input.
    def failed_audio(folder, state, stage, audio, raw):
        if stage == "speakers":
            audio = audio.with_name("missing-work-audio.wav")
        return original(folder, state, stage, audio, raw)

    injection = (patch("local_models.alignment_folder", return_value=APP/"checks/missing-align-model")
                 if fault == "align" else patch("jobs.run_worker", side_effect=failed_audio))
    sys.argv = ["cli.py", "transcribe", "-"]
    with injection:
        return cli.main()


def verify(fault):
    request = dict(input=str(BASE/"시험 음성/05-en_us.wav"),
                   settings=dict(language="en", align="word", speakers="auto"))
    cmd = [sys.executable, str(Path(__file__).resolve()), "--child", fault]
    proc = subprocess.run(cmd, input=json.dumps(request).encode(), capture_output=True)
    state = json.loads(proc.stdout)
    assert (proc.returncode, state["status"], state["error"]["stage"]) == (3, "partial", fault), state
    other = "speakers" if fault == "align" else "align"
    assert state["optional_stages"][other]["status"] == "completed"
    assert state["optional_stages"][fault]["status"] == "failed"
    assert set(state["files"]) == {"json", "md", "txt", "srt"}
    draft = state["checkpoints"]["transcribe"]
    export = invoke("export", dict(job_id=state["job_id"], revision_id=draft["revision_id"]))
    assert set(export["files"]) == {"json", "md", "txt", "srt"}
    assert checksum(Path(export["files"]["json"])) == draft["sha256"]
    assert invoke("status", {"job_id": state["job_id"]})["revision_id"] == state["revision_id"]
    assert all(Path(f).is_file() for f in state["files"].values())
    print(fault, state["job_id"], state["error"]["code"], other, "completed; original and current exports OK", flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        sys.exit(fault_child(sys.argv[2]))
    verify("align")
    verify("speakers")
