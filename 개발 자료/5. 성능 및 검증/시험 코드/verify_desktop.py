"""Launch the real WinExe, then exercise the same native controls against real CPU jobs."""
import ctypes as C
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import subprocess
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch
from uuid import uuid4

from PIL import ImageGrab
from job_artifacts import read_record
from desktop_app import Desktop,MODELS
from runtime import APP,RUNS
from verify_stage1 import DATA,invoke
from jobs import read_json
from outputs import checksum,json_bytes

user=C.windll.user32
user.GetAncestor.restype=W.HWND
user.GetAncestor.argtypes=[W.HWND,W.UINT]
user.SendMessageW.argtypes=[W.HWND,W.UINT,W.WPARAM,W.LPARAM]
WINDOW_TITLE="로컬 전사"


def windows():
    handles=set()
    @C.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
    def visit(hwnd,param):
        buf=C.create_unicode_buffer(160)
        user.GetWindowTextW(W.HWND(hwnd),buf,len(buf))
        if buf.value==WINDOW_TITLE and user.IsWindowVisible(W.HWND(hwnd)): handles.add(hwnd)
        return True
    user.EnumWindows(visit,0)
    return handles


def measure(pid):
    from worker import MemoryCounters
    api=C.windll.kernel32
    api.OpenProcess.restype=W.HANDLE
    handle=W.HANDLE(api.OpenProcess(0x410,False,pid))
    memory=MemoryCounters(); memory.cb=C.sizeof(memory)
    times=[W.FILETIME() for _ in range(4)]
    try:
        assert C.windll.psapi.GetProcessMemoryInfo(handle,C.byref(memory),memory.cb)
        assert api.GetProcessTimes(handle,*(C.byref(t) for t in times))
        cpu=sum((t.dwHighDateTime<<32)+t.dwLowDateTime for t in times[2:])/1e7
        return dict(working_mib=round(memory.WorkingSetSize/2**20,2),peak_mib=round(memory.PeakWorkingSetSize/2**20,2),cpu=cpu)
    finally:
        api.CloseHandle(handle)


def launcher():
    previous=windows()
    subprocess.run([str(APP/"로컬 전사.exe")],check=True)
    deadline=time.monotonic()+45
    while not (created:=windows()-previous):
        assert time.monotonic()<deadline,"launcher window missing"
        time.sleep(.1)
    hwnd=W.HWND(created.pop())
    pid=W.DWORD()
    user.GetWindowThreadProcessId(hwnd,C.byref(pid))
    try:
        time.sleep(6)
        start=measure(pid.value)
        time.sleep(2)
        end=measure(pid.value)
        return dict(pid=pid.value,working_mib=end["working_mib"],peak_mib=end["peak_mib"],
                    idle_cpu_seconds_over_2s=round(end["cpu"]-start["cpu"],4))
    finally:
        user.PostMessageW(hwnd,0x10,0,0)


def drop(root,path,*,post=False):
    kernel=C.windll.kernel32
    kernel.GlobalAlloc.argtypes=[W.UINT,C.c_size_t]; kernel.GlobalAlloc.restype=W.HGLOBAL
    kernel.GlobalLock.argtypes=[W.HGLOBAL]; kernel.GlobalLock.restype=C.c_void_p
    kernel.GlobalUnlock.argtypes=[W.HGLOBAL]
    import struct
    blob=struct.pack("<IiiII",20,0,0,0,1)+(str(path)+"\0\0").encode("utf-16-le")
    handle=kernel.GlobalAlloc(0x42,len(blob))
    addr=kernel.GlobalLock(handle)
    C.memmove(addr,blob,len(blob)); kernel.GlobalUnlock(handle)
    hwnd=user.GetAncestor(root.winfo_id(),2)
    if post:
        user.PostMessageW.argtypes=[W.HWND,W.UINT,W.WPARAM,W.LPARAM]
        if not user.PostMessageW(hwnd,0x233,handle,0):
            kernel.GlobalFree(W.HGLOBAL(handle))
            raise C.WinError()
    else:
        user.SendMessageW(hwnd,0x233,handle,0)


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


def button(parent,title):
    return next(w for w in descendants(parent) if isinstance(w,ttk.Button) and w.cget("text")==title)


def main():
    evidence={"launcher":launcher()}
    root=tk.Tk()
    app=Desktop(root)
    def wait(predicate,limit=250):
        until=time.monotonic()+limit
        while True:
            root.update()
            if predicate(): return
            if time.monotonic()>until: raise AssertionError(app.message.get())
            time.sleep(.035)
    def done():
        return not app.processing and not app.busy
    def snap(name):
        root.update_idletasks(); root.update()
        hwnd=user.GetAncestor(root.winfo_id(),2)
        shot=ImageGrab.grab(window=hwnd)
        assert shot.width>=740 and shot.getextrema()[0][1]-shot.getextrema()[0][0]>40
        shot.save(APP/name)
    try:
        wait(lambda:app.cap)
        video=next((APP/"checks").glob("*/다중.mp4"))
        with patch("desktop_app.filedialog.askopenfilename",return_value=str(video)):
            button(root,"파일 선택…").invoke()
        wait(lambda:app.media is not None)
        assert len(app.tracks)==2 and not app.track.get()
        app.trackbox.current(1)
        app.language.set("일본어")
        app.sync_controls()
        app.start_button.invoke()
        wait(lambda:done() and app.result)
        assert app.result["track"]==2 and "インターネット" in app.result["segments"][0]["text"]
        evidence["video_job"]=app.job
        drop(root,DATA/"03-한국어-모델비교.wav")
        wait(lambda:done() and app.media and Path(app.media["path"]).suffix==".wav")
        app.language.set("한국어")
        button(root,"세부 설정·프리셋").invoke()
        wait(lambda:any(isinstance(w,tk.Toplevel) for w in root.winfo_children()))
        win=next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
        next(w for w in descendants(win) if isinstance(w,ttk.Checkbutton) and w.cget("text")=="시간 정렬").invoke()
        next(w for w in descendants(win) if type(w) is ttk.Entry).insert(0,"한국어 · 시간 정렬")
        button(win,"현재 조합 저장").invoke()
        wait(lambda:done() and app.preset)
        app.align.set(False)
        button(root,"세부 설정·프리셋").invoke()
        wait(lambda:any(isinstance(w,tk.Toplevel) for w in root.winfo_children()))
        win=next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
        listing=next(w for w in descendants(win) if isinstance(w,ttk.Combobox) and int(w.cget("width"))==25)
        listing.current(len(listing.cget("values"))-1)
        button(win,"불러오기").invoke()
        assert app.align.get()
        app.sync_controls()
        app.start_button.invoke()
        wait(lambda:(app.processing and app.state.get("stage")=="transcribe") or not app.processing)
        assert app.processing,(app.message.get(),app.state.get("error"))
        app.sync_controls()
        app.cancel_button.invoke()
        wait(lambda:done() and app.state.get("status")=="cancelled")
        app.sync_controls()
        app.resume_button.invoke()
        wait(lambda:done() and app.result)
        assert app.result["applied_language"]=="ko" and app.result["alignment_language"]=="ko"
        base=app.current_view
        old_hashes={k:checksum(p) for k,p in app.state["files"].items()}
        evidence.update(job_id=app.job,original=base,preset=app.state["preset"])
        approved=read_json(APP/"3단계 측정값.json")["acceptance_rerun"]["baselines"]["repeat"]
        old_state=read_record(RUNS/approved["job_id"])
        from quality import revision
        assert app.result["segments"]==revision(old_state,approved["revision_id"])["segments"]
        snap("4단계 전사 화면.png")
        app.reader.advanced(1)
        which=next(i for i,r in enumerate(app.issues) if any(s["reason"]=="speech_gap" for s in r["signals"]))
        app.regions.selection_set(str(which))
        root.update()
        button(root,"원음 듣기").invoke()
        wait(done)
        assert app.message.get().startswith("원음 재생"),app.message.get()
        app.stop_sound()
        app.a.set("18000"); app.b.set("27500")
        button(root,"부분 재전사").invoke()
        attempt=app.retry_attempt
        wait(lambda:(RUNS/app.job/f"retry-active-{attempt}.json").exists())
        app.sync_controls()
        app.cancel_button.invoke()
        wait(done)
        assert "취소했습니다" in app.message.get() and invoke("status",{"job_id":app.job})["revision_id"]==base
        evidence["cancelled_retry_attempt"]=attempt
        button(root,"부분 재전사").invoke()
        wait(lambda:done() and app.proposal)
        assert app.proposal["comparison"]["after"] and not app.proposal["comparison"]["apply_blocks"]
        evidence["candidate"]=app.proposal["candidate_id"]
        assert invoke("status",{"job_id":app.job})["revision_id"]==base
        snap("4단계 품질 검토 화면.png")
        app.apply_button.invoke()
        button(root,"반영").invoke()
        wait(lambda:done() and app.current_view and app.current_view!=base)
        applied=app.current_view
        assert len(app.result["segments"])==4
        app.book.select(app.pages[2]); app.history.selection_set(base)
        button(root,"이 판으로 복원…").invoke()
        button(root,"복원").invoke()
        wait(lambda:done() and app.current_view not in (None,base,applied))
        assert all(checksum(app.state["files"][k])==old_hashes[k] for k in ("txt","md","srt"))
        evidence.update(applied=applied,restored=app.current_view)
        button(root,"이전 작업 열기").invoke()
        wait(lambda:any(isinstance(w,tk.Toplevel) for w in root.winfo_children()))
        win=next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
        tree=next(w for w in descendants(win) if isinstance(w,ttk.Treeview))
        tree.selection_set(evidence["video_job"])
        win.update()
        button(win,"선택한 작업 열기").invoke()
        wait(lambda:done() and app.job==evidence["video_job"] and app.result)
        print("PASS",json.dumps(evidence,ensure_ascii=False),flush=True)
        (APP/"checks"/"stage4-desktop.json").write_bytes(json_bytes(evidence))
    finally:
        app.close()


def verify_reopen():
    evidence=read_json(APP/"checks/stage4-desktop.json")
    root=tk.Tk()
    app=Desktop(root)
    root.geometry("780x550")
    def wait(predicate):
        deadline=time.monotonic()+30
        while not predicate():
            root.update()
            assert time.monotonic()<deadline,app.message.get()
            time.sleep(.03)
    try:
        wait(lambda:app.cap)
        app.call("status",dict(job_id=evidence["video_job"]),app.attach,"작업 열기")
        wait(lambda:app.result and app.media and not app.busy)
        assert app.language.get()=="일본어" and app.tracks[app.track.get()]==2
        assert app.current_view==app.state["revision_id"]
        assert app.file.get()==app.state["source"]["path"]==app.media["path"]
        app.reader.advanced(1)
        root.update()
        retry=button(root,"부분 재전사")
        assert retry.winfo_ismapped() and retry.winfo_rootx()+retry.winfo_width()<=root.winfo_rootx()+root.winfo_width()
        drop(root,DATA/"04-무음.wav")
        wait(lambda:app.media and app.media["path"].endswith("04-무음.wav"))
        assert not app.job and not app.result and not app.history.get_children()
        print("PASS reopen actual MP4 track, 780x550 layout, drop clears previous result")
    finally:
        app.close()


def extra_run(marker=None):
    root=tk.Tk()
    app=Desktop(root)
    deadline=time.monotonic()+90
    def wait(condition):
        while not condition():
            root.update()
            assert time.monotonic()<deadline,app.message.get()
            time.sleep(.04)
    wait(lambda:app.cap)
    if marker is None:
        app.load_file(next((APP/"checks").glob("*/영상만.mp4")))
        wait(lambda:not app.busy)
        assert not app.media and "오디오" in app.message.get()
    app.load_file(DATA/("05-en_us.wav" if marker else "03-한국어-모델비교.wav"))
    wait(lambda:app.media)
    if marker:
        app.language.set("영어")
        app.align.set(True)
    else:
        app.basic_boxes["모델"].set("Large-v3")
        button(root,"세부 설정·프리셋").invoke()
        wait(lambda:any(isinstance(w,tk.Toplevel) for w in root.winfo_children()))
        win=next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
        next(w for w in descendants(win) if isinstance(w,ttk.Combobox) and "2명" in w.cget("values")).set("2명")
        for w in descendants(win):
            if isinstance(w,ttk.Checkbutton) and w.cget("text") in ("TXT","SRT"): w.invoke()
        button(win,"닫기").invoke()
    app.start()
    if marker:
        wait(lambda:app.state.get("stage")=="transcribe")
        marker.write_text(app.job,encoding="ascii")
    else:
        wait(lambda:not app.busy and not app.processing and app.result)
        s=app.state
        assert set(s["files"])=={"json","md"} and s["effective_settings"]["model"]=="large-v3"
        assert s["effective_settings"]["speakers"]==2 and s["optional_stages"]["align"]["status"]=="off"
        assert app.result["speaker_turns"] and "SPEAKER_" in Path(s["files"]["md"]).read_text("utf-8")
        print("PASS GUI Large-v3, speaker count 2, alignment off, MD only, video input error",app.job)
        (APP/"checks/stage4-gui-options.txt").write_text(app.job,encoding="ascii")
    app.close()


if __name__=="__main__":
    import sys
    if sys.argv[1:]==["--reopen"]:
        verify_reopen()
    elif sys.argv[1:2]==["--close"]:
        extra_run(Path(sys.argv[2]))
    elif sys.argv[1:]==["--options"]:
        extra_run()
    else:
        main()
