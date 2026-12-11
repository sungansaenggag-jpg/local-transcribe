"""Check the actual Windows launcher and a saved job in the independently installed local copy."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from job_artifacts import read_record
from runtime import APP

EVIDENCE = APP / "문서/8.7 최종 통합 검증/측정"


def launch(executable):
    from verify_desktop import measure, user, windows
    from verify_recovery import processes
    prior = windows()
    started = time.perf_counter()
    launcher = subprocess.Popen([executable],cwd=executable.parent)
    try:
        launcher.wait(timeout=15)
        assert launcher.returncode==0
        deadline = started+60
        while time.perf_counter()<deadline:
            tree = processes()
            for window in windows()-prior:
                pid = wintypes.DWORD()
                user.GetWindowThreadProcessId(wintypes.HWND(window),ctypes.byref(pid))
                ancestor = pid.value
                while ancestor and ancestor!=launcher.pid:
                    ancestor = tree.get(ancestor,0)
                if ancestor==launcher.pid:
                    break
            else:
                time.sleep(.05)
                continue
            break
        else:
            raise TimeoutError("Expected a visible window owned by the launcher")
        visible_s=time.perf_counter()-started
        try:
            time.sleep(30)
            return dict(pid=pid.value, visible_s=round(visible_s,3), working_mib=measure(pid.value)["working_mib"])
        finally:
            user.PostMessageW(wintypes.HWND(window),0x10,0,0)
    finally:
        if launcher.poll() is None:
            launcher.terminate()
            launcher.wait()


def reader(job):
    import tkinter as tk
    from desktop_app import Desktop
    from verify_basic_flow import wait
    from verify_desktop import user
    from verify_home import capture_window
    from runtime import RUNS
    app=Desktop(tk.Tk())
    try:
        wait(app,lambda:app.cap and not app.busy)
        app.call("status",dict(job_id=job),app.attach,"작업 열기")
        wait(app,lambda:app.reader and app.reader.player.mode=="ready" and not app.busy)
        state=read_record(RUNS/job)
        assert app.current_view==state["revision_id"] and all(Path(v).is_relative_to(APP) for v in state["files"].values())
        p=app.reader.player
        p.toggle()
        wait(app,lambda:p.mode=="playing" and p.frame>1600)
        played=p.frame
        app.stop_sound()
        capture_window(user.GetAncestor(app.root.winfo_id(),2)).save(Path(os.environ["STAGE87_RELOCATED_CAPTURE"]))
        return dict(job=job,revision=app.current_view,frame=played,
                    theme=app.root.tk.call("ttk::style","theme","use"),formats=list(state["files"]))
    finally:
        app.close()


def run():
    bench=APP/"checks/stage87/새 설치/작업책상"
    program=bench/"프로그램"
    py=bench/"검증/.venv/Scripts/python.exe"
    job=json.loads((EVIDENCE/"별도 설치와 오프라인.json").read_bytes())["job_id"]
    path=EVIDENCE/"다른 경로의 GUI.json"
    records=dict(launcher=[])
    for _ in range(3):
        records["launcher"].append(launch(program/"로컬 전사.exe"))
        path.write_text(json.dumps(records,indent=2),"utf-8")
    env=os.environ|{"HF_HUB_OFFLINE":"1","TRANSFORMERS_OFFLINE":"1","HF_HOME":str(bench/"시험 사용자 캐시/hf"),
                    "STAGE87_RELOCATED_CAPTURE":str(EVIDENCE.parent/"화면/다른 경로의 결과.png")}
    # Import only the measuring helper from the original tree after binding the app from the copy.
    code=("import sys,json,pathlib; import desktop_app,runtime; "
          "assert runtime.APP==pathlib.Path.cwd() and pathlib.Path(sys.executable).is_relative_to(runtime.APP.parent); "
          "sys.path.append(sys.argv[1]); from verify_stage87_relocated import reader; print(json.dumps(reader(sys.argv[2])))")
    records["reader"]=json.loads(subprocess.check_output([py,"-X","utf8","-B","-c",code,str(APP),job],cwd=program,env=env))
    path.write_text(json.dumps(records,ensure_ascii=False,indent=2),"utf-8")
    print(records,flush=True)


if __name__=="__main__":
    run()
