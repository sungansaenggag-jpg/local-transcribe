"""Exercise the real auxiliary job, preset, diagnostic, cancel, reconnect and recovery paths."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch
from uuid import uuid4

from job_artifacts import read_record
from desktop_app import Desktop
from jobs import read_json
from locking import locked
from outputs import checksum, json_bytes, publish
from presets import STORE
from runtime import APP, RUNS
from verify_auxiliary import capture, modal, save, settled
from verify_basic_flow import wait
from verify_desktop import button, descendants, launcher, measure
from verify_stage1 import DATA


def close_during_job(source,marker):
    root=tk.Tk()
    app=Desktop(root)
    wait(app,lambda:app.cap and settled(app))
    app.load_file(source)
    wait(app,lambda:app.media and settled(app))
    app.align.set(True)
    app.start()
    wait(app,lambda:app.state.get("stage")=="transcribe")
    marker.write_text(app.job,encoding="ascii")
    app.close()


def archive_test_presets(folder):
    # Keep the records as test evidence without filling the user's preset picker.
    name="8.6 검증 · "+folder.name[:8]
    with locked(STORE.with_suffix(".lock")):
        items=read_json(STORE)
        own=[p for p in items if p["name"]==name]
        if own:
            publish(folder/"시험 프리셋.json",json_bytes(own),replace=True)
            publish(STORE,json_bytes([p for p in items if p["name"]!=name]),replace=True)


def exercise():
    folder=APP/"checks"/"ui86"/str(uuid4())
    folder.mkdir(parents=True)
    source=folder/"시험 원음.wav"
    shutil.copyfile(DATA/"03-한국어-모델비교.wav",source)
    marker=folder/"job.txt"
    root=tk.Tk()
    app=Desktop(root)
    evidence={}
    def jobs():
        app.open_jobs()
        wait(app,lambda:settled(app))
        win=modal(app)
        return win,next(w for w in descendants(win) if isinstance(w,ttk.Treeview))
    def reopen(job,action="선택한 작업 열기"):
        win,tree=jobs()
        tree.selection_set(job); tree.see(job); win.update()
        button(win,action).invoke()
    def memory():
        return measure(os.getpid())["working_mib"]
    try:
        wait(app,lambda:app.cap and settled(app))
        evidence["home_test_mib"]=memory()
        app.home.show_environment()
        win=modal(app)
        button(win,"환경 진단").invoke()
        wait(app,lambda: any("진단 완료" in w.cget("text") for w in descendants(win) if isinstance(w,tk.Label)))
        capture(win,"실행 환경 진단")
        evidence["doctor_mib"]=memory()
        broken=subprocess.run([sys.executable,"-X","utf8","-B",__file__,"--doctor-fault",str(folder/"absent-models")],
                              capture_output=True)
        fault=json.loads(broken.stdout)
        assert broken.returncode==3 and not fault["error"]["checks"]["models"]["turbo"]["ready"]
        with patch.object(app,"async_call",side_effect=lambda command,args,done:root.after_idle(lambda:done(fault))):
            button(win,"환경 진단").invoke()
            wait(app,lambda:not app.cap["models"]["turbo"]["ready"])
        assert any("사용 불가" in w.cget("text") for w in descendants(win) if isinstance(w,tk.Label))
        capture(win,"진단 오류 안내")
        button(win,"환경 진단").invoke()
        wait(app,lambda:app.cap["models"]["turbo"]["ready"])
        button(win,"닫기").invoke()
        app.settings_dialog()
        wait(app,lambda:settled(app))
        win=modal(app)
        name="8.6 검증 · "+folder.name[:8]
        next(w for w in descendants(win) if type(w) is ttk.Entry).insert(0,name)
        next(w for w in descendants(win) if isinstance(w,ttk.Checkbutton) and w.cget("text")=="시간 정렬").invoke()
        button(win,"현재 조합 저장").invoke()
        wait(app,lambda:settled(app) and app.preset)
        version=app.preset.copy()
        app.align.set(False)
        app.settings_dialog()
        wait(app,lambda:settled(app))
        win=modal(app)
        listing=next(w for w in descendants(win) if isinstance(w,ttk.Combobox) and int(w.cget("width"))==25)
        listing.set(name+" · 1판")
        capture(win,"세부 설정과 프리셋")
        evidence["preset_mib"]=memory()
        button(win,"불러오기").invoke()
        assert app.align.get() and app.preset==version
        evidence["preset"]=version
        app.settings_dialog()
        wait(app,lambda:settled(app))
        win=modal(app)
        next(w for w in descendants(win) if isinstance(w,ttk.Checkbutton) and w.cget("text")=="시간 정렬").invoke()
        next(w for w in descendants(win) if type(w) is ttk.Entry).insert(0,name)
        button(win,"현재 조합 저장").invoke()
        wait(app,lambda:settled(app) and app.preset["version"]==2)
        versions=[p for p in read_json(RUNS/"presets.json") if p["name"]==name]
        assert [(p["version"],p["settings"]["align"]) for p in versions]==[(1,"word"),(2,"off")]
        # The child closes its GUI process while its independent CLI is still transcribing.
        subprocess.run([sys.executable,"-X","utf8","-B",__file__,"--close",str(source),str(marker)],check=True)
        job=marker.read_text("ascii")
        reopen(job)
        wait(app,lambda:app.job==job and app.processing and app.state.get("status")=="running")
        capture(root,"실행 중인 작업")
        wait(app,lambda:app.state.get("stage")=="align" and app.state.get("checkpoints",{}).get("transcribe"))
        base=app.state["checkpoints"]["transcribe"].copy()
        app.cancel()
        wait(app,lambda:settled(app) and app.state["status"]=="cancelled" and app.result)
        assert checksum(base["json"])==base["sha256"]
        capture(root,"취소된 작업")
        moved=folder/"옮긴 시험 원음.wav"
        source.rename(moved)
        with patch("desktop_app.filedialog.askopenfilename",return_value=str(DATA/"04-무음.wav")):
            app.resume()
        wait(app,lambda:settled(app))
        assert "같은 내용과 트랙" in app.message.get(),app.message.get()
        assert read_json(RUNS/job/"job.json")["source"]["path"]==str(source)
        with patch("desktop_app.filedialog.askopenfilename",return_value=str(moved)):
            app.resume()
        wait(app,lambda:settled(app) and app.state["status"]=="completed" and app.result)
        assert app.state["source"]["path"]==str(moved) and app.state["checkpoints"]["transcribe"]==base
        rev=app.current_view
        hashes={k:checksum(v) for k,v in app.state["files"].items()}
        again=folder/"최종 위치.wav"
        moved.rename(again)
        for path,success in ((DATA/"04-무음.wav",False),(again,True)):
            with patch("desktop_app.filedialog.askopenfilename",return_value=str(path)):
                reopen(job,"원음 다시 연결…")
                wait(app,lambda:settled(app))
                relink=modal(app)
                if success: capture(relink,"원음 다시 연결")
                button(relink,"파일 선택…").invoke()
                wait(app,lambda:settled(app))
            state=read_record(RUNS/job)
            assert state["source"]["path"]==str(again if success else moved)
            assert state["revision_id"]==rev and all(checksum(state["files"][k])==v for k,v in hashes.items())
        wait(app,lambda:app.reader.player.mode=="ready")
        app.reader.player.toggle()
        wait(app,lambda:app.reader.player.frame>0)
        app.stop_sound()
        evidence.update(reopened_running_job=job,reused_checkpoint=base["revision_id"],resumed_revision=rev,
                        moved_source_hash=checksum(again))
        win,tree=jobs()
        filt=next(w for w in descendants(win) if isinstance(w,ttk.Combobox))
        for label in ("부분 완료","오류","중단됨","취소됨","완료"):
            filt.set(label); filt.event_generate("<<ComboboxSelected>>"); root.update()
            assert all(tree.item(i,"values")[1]==label for i in tree.get_children())
        filt.set("부분 완료"); filt.event_generate("<<ComboboxSelected>>");root.update()
        partial=next(i for i in tree.get_children() if read_json(RUNS/i/"job.json")["error"]["stage"] in ("align","speakers") and
                     Path(read_json(RUNS/i/"job.json")["source"]["path"]).exists())
        tree.selection_set(partial);tree.see(partial)
        capture(win,"이전 작업 목록")
        evidence["jobs_mib"]=memory()
        button(win,"선택한 작업 열기").invoke()
        wait(app,lambda:app.job==partial and app.result and settled(app))
        assert "부분 완료" in app.message.get() and app.reader.resume_button.winfo_ismapped()
        capture(root,"부분 완료 안내")
        app.reader.save_dialog()
        win=modal(app); button(win,"저장").invoke()
        wait(app,lambda:settled(app))
        assert "저장 완료" in app.message.get()
        evidence["partial_export"]=partial
        req=dict(input=str(DATA/"05-en_us.wav"),settings=dict(language="en"))
        proc=subprocess.run([sys.executable,"-X","utf8","-B",__file__,"--fault"],input=json.dumps(req).encode(),capture_output=True)
        failure=json.loads(proc.stdout)
        assert proc.returncode==3 and failure["status"]=="failed" and not failure["revision_id"]
        evidence["injected_worker_failure"]=failure["job_id"]
        win,tree=jobs()
        failed=evidence["injected_worker_failure"]
        assert tree.item(failed,"values")[1]=="오류"
        tree.selection_set(failed); win.update(); button(win,"선택한 작업 열기").invoke()
        wait(app,lambda:app.job==failed and settled(app))
        assert app.operation_panel.winfo_ismapped() and app.state["error"]["message"] in app.message.get()
        capture(root,"실패한 작업 안내")
        evidence["failed_opened"]=failed
        evidence["gui_peak_mib"]=measure(os.getpid())["peak_mib"]
    finally:
        app.close()
    archive_test_presets(folder)
    evidence["launcher"]=launcher()
    save("작업 조작 검증.json",evidence)
    print("PASS operations",evidence,flush=True)


if __name__=="__main__":
    if sys.argv[1:2]==["--doctor-fault"]:
        import cli
        empty=Path(sys.argv[2])
        sys.argv=["cli.py","doctor"]
        with patch("runtime.MODELS",empty):
            sys.exit(cli.main())
    elif sys.argv[1:]==["--fault"]:
        import cli
        import jobs as pipeline
        original=pipeline.run_worker
        def missing_input(folder,state,stage,audio,raw):
            return original(folder,state,stage,folder/"absent-test-audio.wav",raw)
        sys.argv=["cli.py","transcribe","-"]
        with patch.object(pipeline,"run_worker",side_effect=missing_input):
            sys.exit(cli.main())
    elif sys.argv[1:2]==["--close"]:
        close_during_job(Path(sys.argv[2]),Path(sys.argv[3]))
    else:
        exercise()
