"""Two real clients request different restorations while the confirmation dialog is open."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tkinter as tk

from job_artifacts import read_record
from desktop_app import Desktop
from outputs import checksum
from runtime import APP,RUNS
from verify_auxiliary import modal
from verify_basic_flow import wait
from verify_desktop import button


def run(job, evidence):
    state=read_record(RUNS/job)
    app=Desktop(tk.Tk())
    try:
        wait(app,lambda:app.cap and not app.busy)
        app.attach(state)
        original=state["revision_id"]
        wait(app,lambda:app.current_view==original and not app.busy)
        checkpoints=state["checkpoints"]
        requested=checkpoints["align"]["revision_id"]
        external=checkpoints["transcribe"]["revision_id"]
        # An earlier run can leave a new head, while the stage snapshots remain immutable.
        assert len({original,requested,external})==3
        digest={k:checksum(v) for k,v in state["files"].items()}
        app.history.selection_set(requested)
        app.restore()
        confirm=modal(app)
        helper=Path.home()/".agents/skills/local-transcribe/scripts/transcribe.py"
        request=dict(job_id=job,revision_id=external,expected_revision_id=original)
        argv=[sys.executable,"-I","-B",helper,"restore-revision","--stdin","--approved-target",external]
        ack=subprocess.check_output(argv,input=json.dumps(request).encode(),env=os.environ|{"LOCAL_TRANSCRIBE_APP":str(APP)})
        changed=json.loads(ack)["revision_id"]
        button(confirm,"복원").invoke()
        wait(app,lambda:not app.busy)
        latest=json.loads((RUNS/job/"job.json").read_bytes())
        report=dict(job=job,old=original,external=changed,stored=latest["revision_id"],gui_view=app.current_view,
                    message=app.message.get(),original_files_intact=all(checksum(v)==digest[k] for k,v in state["files"].items()))
        evidence.write_text(json.dumps(report,ensure_ascii=False,indent=2),"utf-8")
        assert latest["revision_id"]==changed and report["original_files_intact"]
        assert app.current_view==changed,report
    finally:
        app.close()


if __name__=="__main__":
    run(sys.argv[1],Path(sys.argv[2]))
