"""Targeted Windows auxiliary-screen checks using real CLI jobs and disposable edits."""
import json
import os
from pathlib import Path
import time
import tkinter as tk
from tkinter import ttk
from score import score
from verify_tree_memory import processes, sample as family_memory

from desktop_app import Desktop
from jobs import read_json
from outputs import checksum
from runtime import APP, RUNS
from verify_basic_flow import wait
from verify_desktop import button, descendants, measure, user
from verify_home import capture_window
from verify_stage1 import DATA

OUT=APP/"문서"/"8.5-8.6 작업 도구"


def capture(widget,name):
    end=time.monotonic()+.35
    while time.monotonic()<end:
        widget.update()
        time.sleep(.01)
    OUT.mkdir(parents=True,exist_ok=True)
    capture_window(user.GetAncestor(widget.winfo_id(),2)).save(OUT/(name+".png"))


def modal(app):
    return next(w for w in descendants(app.root) if isinstance(w,tk.Toplevel) and w.winfo_ismapped())


def save(name,values):
    (OUT/name).write_text(json.dumps(values,indent=2,ensure_ascii=False),encoding="utf-8")


def settled(app):
    return not app.busy and not app.processing


def review():
    root=tk.Tk()
    app=Desktop(root)
    evidence={}
    try:
        wait(app,lambda:app.cap and settled(app))
        app.load_file(DATA/"03-한국어-모델비교.wav")
        wait(app,lambda:app.media and settled(app))
        app.align.set(True)
        app.start()
        wait(app,lambda:app.result and settled(app))
        old=app.current_view
        files=dict(app.state["files"])
        digests={k:checksum(v) for k,v in files.items()}
        app.reader.advanced(1)
        app.a.set(0); app.b.set(30001)
        app.retry()
        assert not app.retry_attempt and "30초" in app.message.get()
        app.a.set(18000); app.b.set(27500)
        app.retry()
        attempt=app.retry_attempt
        wait(app,lambda:(RUNS/app.job/f"retry-active-{attempt}.json").exists())
        app.cancel()
        wait(app,lambda:settled(app))
        assert "취소했습니다" in app.message.get() and read_json(RUNS/app.job/"job.json")["revision_id"]==old
        for model,vad in (("Turbo",True),("Large-v3",False)):
            app.retry_model.set(model);app.vad.set(vad)
            app.retry()
            peak=0
            def check_worker():
                nonlocal peak
                peak=max(peak,sum(w for w,_ in family_memory(processes(),os.getpid())))
                return settled(app)
            wait(app,check_worker)
            c=app.proposal
            assert c and c["request"]["vad"]==("on" if vad else "off") and app.can_apply()
            comparison=c["comparison"]
            assert comparison["after"] and comparison["after"] in app.review_ui.boxes[1][2].get("1.0","end")
            assert all(checksum(v)==digests[k] for k,v in files.items())
            reference=read_json(DATA/"시험 음성 기준.json")["benchmark"]["turns"][2]["text"]
            rating=score(reference,comparison["after"])
            assert rating["errors"]==0 and comparison["before"]==""
            evidence[model]=dict(candidate=c["candidate_id"],text=comparison["after"],before=comparison["before"],
                                 target_score=rating,process_family_sampled_mib=round(peak/2**20,2))
        root.geometry("1000x790")
        capture(root,"후보 비교")
        root.geometry("736x760")
        capture(root,"후보 상하 비교")
        assert app.can_apply() and app.apply_button.instate(["!disabled"])
        root.geometry("1000x790")
        evidence["compare_gui_mib"]=measure(os.getpid())["working_mib"]
        app.apply()
        button(modal(app),"취소").invoke()
        assert read_json(RUNS/app.job/"job.json")["revision_id"]==old
        app.apply()
        capture(modal(app),"후보 반영 확인")
        button(modal(app),"반영").invoke()
        wait(app,lambda:app.current_view not in (None,old) and settled(app))
        applied=app.current_view
        assert app.result["parent_revision_id"]==old
        app.reader.advanced(1)
        app.candidate_key.set(next(k for k,v in app.candidate_names.items() if v==evidence["Large-v3"]["candidate"]))
        app.load_candidate()
        wait(app,lambda:settled(app))
        assert not app.can_apply() and app.apply_button.instate(["disabled"])
        app.reader.history_dialog()
        win=modal(app)
        capture(win,"변경 이력")
        listing=next(w for w in descendants(win) if isinstance(w,ttk.Treeview))
        assert sum("현재 판" in listing.item(i,"values") for i in listing.get_children())==1
        listing.selection_set(old)
        button(win,"선택한 판 보기").invoke()
        wait(app,lambda:app.current_view==old and settled(app))
        app.reader.history_dialog()
        win=modal(app)
        button(win,"이 판으로 복원…").invoke()
        capture(modal(app),"이전 판 복원 확인")
        button(modal(app),"복원").invoke()
        wait(app,lambda:app.current_view not in (None,old,applied) and settled(app))
        assert all(checksum(v)==digests[k] for k,v in files.items())
        assert all(checksum(app.state["files"][k])==digests[k] for k in ("txt","md","srt"))
        evidence.update(job=app.job,base=old,applied=applied,restored=app.current_view)
        trial=read_json(APP/"3단계 측정값.json")["acceptance_rerun"]
        sample=next(v for v in trial["retries"] if v["case"]=="coffee" and v["blocks"] and "커피" in v["raw"])
        req=sample["request"]
        app.call("status",dict(job_id=req["job_id"]),app.attach,"작업 열기")
        wait(app,lambda:app.job==req["job_id"] and app.result and settled(app))
        app.view(req["expected_revision_id"])
        wait(app,lambda:app.current_view==req["expected_revision_id"] and settled(app))
        app.reader.advanced(1)
        app.candidate_key.set(next(k for k,v in app.candidate_names.items() if v==req["candidate_id"]))
        app.load_candidate()
        wait(app,lambda:settled(app))
        assert "커피" in app.compare.get("1.0","end") and "반영 제한" in app.compare.get("1.0","end") and not app.can_apply()
        evidence["coffee"]=dict(candidate=req["candidate_id"],blocks=sample["blocks"])
        save("후보 검증.json",evidence)
        print("PASS review",evidence,flush=True)
    finally:
        app.close()


if __name__=="__main__":
    review()
