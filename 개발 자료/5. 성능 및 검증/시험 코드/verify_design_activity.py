"""Observe an owned run, reopen it and cancel it through the same desktop controls."""
import json
import time
import tkinter as tk
from pathlib import Path
from desktop_app import Desktop
from runtime import APP
from verify_desktop import user
from verify_home import capture_window
from verify_basic_flow import wait

def run():
    root=tk.Tk()
    app=Desktop(root)
    evidence=APP/"문서/승인 디자인 구현"
    try:
        wait(app,lambda:app.cap and not app.busy)
        app.load_file(str((APP.parent/"검증/시험 음성/03-한국어-모델비교.wav").resolve()))
        wait(app,lambda:app.media and not app.busy)
        start=time.monotonic()
        app.home.start.invoke()
        wait(app,lambda:app.home.activity.winfo_ismapped() and app.state.get("stage")=="transcribe")
        wait(app,lambda:app.home.elapsed.cget("text") not in ("","00:00"))
        tick=app.home.activity["value"]
        wait(app,lambda:app.home.activity["value"]!=tick,4)
        mm,ss=map(int,app.home.elapsed.cget("text").split(":"))
        delta=abs(mm*60+ss-(time.monotonic()-start))
        assert delta<2 and app.home.status.winfo_rootx()+app.home.status.winfo_width()<=app.home.cancel.winfo_rootx()
        capture_window(user.GetAncestor(root.winfo_id(),2)).save(evidence/"01b 실행 중.png")
        job=app.job
        app.close()
        root=tk.Tk()
        app=Desktop(root)
        wait(app,lambda:app.cap and not app.busy)
        app.call("status",dict(job_id=job),app.attach,"작업 열기")
        wait(app,lambda:app.home.activity.winfo_ismapped())
        assert app.started_at is None and app.home.elapsed.cget("text")==""
        app.home.cancel.invoke()
        wait(app,lambda:not app.processing and app.state.get("status")=="cancelled")
        wait(app,lambda:not app.home.activity.winfo_manager())
        data=dict(job=job,observed_elapsed_delta_s=round(delta,3),reopened_elapsed="unknown",
                  cancelled=app.state["status"],indicator_removed=True)
        (evidence/"실행 상태 측정.json").write_text(json.dumps(data,indent=2),"utf-8")
        print(data)
    finally:app.close()

if __name__=="__main__":run()
