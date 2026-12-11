"""Exercise one disposable job across the desktop, installed skill and immutable result files."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tkinter as tk

from desktop_app import Desktop
from outputs import checksum
from runtime import APP,BASE
from verify_auxiliary import modal
from verify_basic_flow import wait
from verify_desktop import button

def skill(cmd,req,*flags):
    helper=Path.home()/".agents/skills/local-transcribe/scripts/transcribe.py"
    assert helper.read_bytes()==(APP/"skills/local-transcribe/scripts/transcribe.py").read_bytes()
    p=subprocess.run([sys.executable,"-I","-B",helper,cmd,"--stdin",*flags],
                     env=os.environ|{"LOCAL_TRANSCRIBE_APP":str(APP)},input=json.dumps(req).encode(),capture_output=True)
    data=json.loads(p.stdout)
    assert p.returncode==0,data
    return data

def main():
    name="GUI 스킬 교차 재검증.json" if len(sys.argv)>1 else "GUI 스킬 교차.json"
    out=APP/"문서/8.7 최종 통합 검증/측정"/name
    app=Desktop(tk.Tk())
    try:
        wait(app,lambda:app.cap and not app.busy)
        if len(sys.argv)>1:
            # Resume only a disposable GUI-created fixture job supplied by the verifier.
            app.call("status",dict(job_id=sys.argv[1]),app.attach,"시험 작업 다시 열기")
        else:
            app.load_file(str(BASE/"시험 음성/03-한국어-모델비교.wav"))
            wait(app,lambda:app.media and not app.busy)
            app.align.set(True)
            app.home.start.invoke()
        wait(app,lambda:app.result and not app.processing and not app.busy,3600)
        assert Path(app.state["source"]["path"])==BASE/"시험 음성/03-한국어-모델비교.wav"
        assert app.state["status"]=="completed" and not app.state.get("edit_requests")
        job=app.job
        req=dict(job_id=job)
        original=app.current_view
        orig_paths=app.state["files"].copy()
        hashes={k:checksum(v) for k,v in orig_paths.items()}
        state=skill("status",req)
        assert state["revision_id"]==original and state["files"]==orig_paths
        review=skill("review",req)
        assert len(app.issues)==review["region_count"]
        app.reader.advanced(1)
        app.a.set(18000);app.b.set(27500)
        app.retry()
        wait(app,lambda:not app.busy and app.proposal,3600)
        cid=app.proposal["candidate_id"]
        assert app.can_apply()
        assert skill("review",req|dict(candidate_id=cid))["apply_blocks"]==[]
        assert all(checksum(path)==hashes[k] for k,path in orig_paths.items())
        app.apply()
        confirm=modal(app)
        prior=app.state["checkpoints"]["transcribe"]["revision_id"]
        restore=skill("restore-revision",req|dict(expected_revision_id=original,revision_id=prior),"--approved-target",prior)
        changed=restore["revision_id"]
        assert changed!=original
        button(confirm,"반영").invoke()
        wait(app,lambda:not app.busy)
        actual=skill("status",req)["revision_id"]
        report=dict(job=job,gui_basis=original,candidate=cid,skill_restored=changed,actual_head=actual,
                    gui_view=app.current_view,can_apply=app.can_apply(),message=app.message.get(),
                    original_files_intact=all(checksum(v)==hashes[k] for k,v in orig_paths.items()))
        out.write_text(json.dumps(report,ensure_ascii=False,indent=2),"utf-8")
        assert actual==changed and report["original_files_intact"]
        wait(app,lambda:not app.busy and app.current_view==changed,6)
        assert not app.can_apply()
        report.update(gui_view=app.current_view,can_apply=False)
        another=skill("transcribe",dict(input=str(BASE/"시험 음성/05-en_us.wav"),settings=dict(language="en",align="word")))
        app.call("status",dict(job_id=another["job_id"]),app.attach,"작업 열기")
        wait(app,lambda:not app.busy and app.current_view==another["revision_id"])
        assert app.state["files"]==another["files"] and app.result["applied_language"]=="en"
        report["skill_to_gui"]=dict(job=app.job,revision=app.current_view,files_equal=True)
        out.write_text(json.dumps(report,ensure_ascii=False,indent=2),"utf-8")
        print(report,flush=True)
    finally:app.close()
if __name__=="__main__":main()
