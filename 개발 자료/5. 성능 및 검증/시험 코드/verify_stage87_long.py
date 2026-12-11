"""Exercise continuous device playback and the two approved GUI job-memory limits."""
import hashlib
import json
from pathlib import Path
import statistics
import sys
import time
import tkinter as tk
import wave

from desktop_app import Desktop
from runtime import APP, RUNS
from verify_basic_flow import wait
from verify_memory_budget import attach
from verify_playback import LONG, submitted_digest

OUT = APP / "문서/8.7 최종 통합 검증/측정"
def record(name, data):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),"utf-8")

def playback(app):
    app.call("status",dict(job_id=LONG),app.attach,"장시간 시험 작업 열기")
    wait(app,lambda:app.reader and app.reader.player.mode=="ready")
    p=app.reader.player
    media=p.media
    expected=hashlib.sha256()
    with wave.open(str(media.pcm),"rb") as stream:
        while block:=stream.readframes(65536):
            expected.update(block)
    start=time.monotonic()
    last=0
    next_report=60
    from verify_session_volume import muted_test_session
    app.root.withdraw()
    with submitted_digest() as output:
        p.toggle()
        assert p.device.start==0 and p.device.end==media.frames
        with muted_test_session():
            while p.mode=="playing":
                app.root.update()
                assert last<=p.frame<=media.frames
                last=p.frame
                if time.monotonic()-start>=next_report:
                    print("played",round(last/16000),"of",media.frames/16000,flush=True)
                    next_report+=60
                if time.monotonic()-start>media.frames/16000+180:raise TimeoutError(last)
                time.sleep(.009)
    row=dict(job=LONG,seconds=round(time.monotonic()-start,3),frames=p.frame,expected_frames=media.frames,
             state=p.mode,expected_pcm=expected.hexdigest(),device_pcm=output.hexdigest())
    record("62분 연속 재생",row)
    assert p.mode=="ended" and p.frame==media.frames and row["device_pcm"]==row["expected_pcm"]

def budget(app,minutes,peak):
    path=APP/"checks/endurance"/f"ko-{minutes}m.wav"
    app.load_file(str(path))
    wait(app,lambda:app.media and not app.busy)
    app.align.set(minutes==62)
    app.speakers.set("자동" if minutes==30 else "끄기")
    start=last=time.monotonic()
    gaps=[]
    stages=set()
    def beat():
        nonlocal last
        now=time.monotonic()
        gaps.append(1000*(now-last))
        last=now
        if app.state.get("stage") not in stages:
            stages.add(app.state.get("stage"))
            print(minutes,app.job,app.state.get("stage"),flush=True)
        app.root.after(100,beat)
    app.root.after(100,beat)
    app.start()
    wait(app,lambda:not app.processing and not app.busy and app.state.get("status") not in (None,"running"),5400)
    s=app.state
    row=dict(minutes=minutes,job=app.job,status=s["status"],error=s.get("error"),
             settings=s["effective_settings"],limit=5*2**30,peak_bytes=peak(),seconds=round(time.monotonic()-start,2),
             files=list(s["files"]),checkpoints=list(s["checkpoints"]),ticks=len(gaps),p95_ms=round(statistics.quantiles(gaps,n=100)[94],2),
             max_ms=round(max(gaps),2),over_1s=sum(g>1000 for g in gaps))
    if s.get("revision_id"):
        wait(app,lambda:app.result and app.reader and app.reader.player.mode=="ready",180)
        app.reader.warning_switch.invoke();app.reader.warning_switch.invoke()
        app.reader.render_page(1)
        row.update(segments=len(app.result["segments"]),warnings=len(app.issues),duration_ms=app.result["duration_ms"],page=app.reader.page)
    record(f"{minutes}분 GUI 제한",row)
    print(row,flush=True)
    assert s["status"] in ("completed","partial") and row["duration_ms"]==minutes*60000 and row["segments"]

if __name__=="__main__":
    mode=sys.argv[1]
    peak=attach(5*2**30) if mode!="play" else None
    app=Desktop(tk.Tk())
    try:
        wait(app,lambda:app.cap and not app.busy)
        if mode=="play":playback(app)
        else:budget(app,int(mode),peak)
    finally:app.close()
