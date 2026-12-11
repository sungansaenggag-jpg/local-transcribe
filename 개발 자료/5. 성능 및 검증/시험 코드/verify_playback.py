"""Exercise the actual Windows transport and save captures and observations from the live result screen."""
from contextlib import contextmanager
import ctypes
import hashlib
import json
from pathlib import Path
import tempfile
import time
import tkinter as tk
from unittest.mock import patch
import wave

from job_artifacts import read_record
from audio_input import decode
from audio_player import clock_text
from desktop_app import Desktop
from runtime import APP, RUNS
from verify_desktop import user
from verify_home import capture_window
from verify_playback_budget import EVIDENCE, LONG
from wave_output import api, Header

VIDEO = "30200c21-4524-4b43-9b98-adf4f8ad28f2"
KOREAN = "c239bf17-c1a8-459c-a75a-ed0db2a810eb"
LEGACY = "1c163378-45ca-4852-b8dd-3aa9641109b2"


def pcm_hash(path):
    digest = hashlib.sha256()
    with wave.open(str(path),"rb") as file:
        while block := file.readframes(16000):
            digest.update(block)
    return digest.hexdigest()


@contextmanager
def submitted_digest():
    """Observe only buffers accepted by the real output driver."""
    write = api.waveOutWrite
    digest = hashlib.sha256()
    def observe(handle, pointer, size):
        status = write(handle, pointer, size)
        if not status:
            header = ctypes.cast(pointer, ctypes.POINTER(Header)).contents
            digest.update(ctypes.string_at(header.data, header.length))
        return status
    with patch.object(api,"waveOutWrite",observe):
        yield digest


def main():
    EVIDENCE.mkdir(parents=True,exist_ok=True)
    root = tk.Tk()
    app = Desktop(root)
    observations = {}

    def wait(condition, seconds=25):
        until = time.monotonic()+seconds
        while True:
            root.update()
            if condition():
                return
            assert time.monotonic() < until, (app.message.get(), app.reader.player.mode if app.reader else None)
            time.sleep(.004)

    def dwell(seconds):
        end = time.monotonic()+seconds
        wait(lambda: time.monotonic() >= end)

    def open_job(job):
        app.call("status",dict(job_id=job),app.attach,"작업 열기")
        wait(lambda: app.job==job and app.result and not app.busy)
        p = app.reader.player
        wait(lambda: p.mode in ("ready","error","legacy"))
        return p

    def capture(filename):
        dwell(.18)
        capture_window(user.GetAncestor(root.winfo_id(),2)).save(EVIDENCE/filename)

    try:
        wait(lambda: app.cap and not app.busy)
        p = open_job(VIDEO)
        assert p.media and p.media.frames==167936
        with tempfile.TemporaryDirectory() as folder:
            hashes = {}
            for track in (1,2):
                path=Path(folder)/f"{track}.wav"
                decode(dict(path=app.state["source"]["path"],track=track),str(path))
                hashes[track]=pcm_hash(path)
            assert hashes[1]!=hashes[2] and hashes[2]==pcm_hash(p.media.pcm)
            observations["mp4_pcm_sha256"]=hashes
        p.button.invoke()
        samples = []
        t0 = time.monotonic()
        while time.monotonic()-t0<1.4:
            root.update()
            assert p.mode=="playing" and p.times.cget("text").startswith(clock_text(p.frame)+" /")
            samples.append(p.device.position()/16-p.frame//16)
            time.sleep(.004)
        assert max(samples)<=50 and min(samples)>=0, (min(samples),max(samples))
        observations["ui_device_ms"] = dict(samples=len(samples),max=max(samples),minimum=min(samples))
        p.button.invoke()
        held = p.frame
        dwell(.45)
        assert p.mode=="paused" and p.frame==held
        # A driver may drain the fragment already inside the sound hardware on pause.
        native1=p.device.position()
        dwell(.3)
        native2=p.device.position()
        assert native1==native2
        observations["pause"]=dict(display_frame=held,device_stable_frame=native2,advance_during_last_300ms=native2-native1)
        p.button.invoke()
        wait(lambda:p.frame>held+1600)
        with submitted_digest() as full:
            p.seek(0)
            wait(lambda:p.mode=="ended",18)
        assert p.frame==p.media.frames and p.device is None and p.timer is None
        assert full.hexdigest()==hashes[2]
        observations["full_output_pcm_sha256"]=full.hexdigest()
        observations["full_mp4_end_frame"]=p.frame

        p=open_job(KOREAN)
        assert p.media and app.issues
        reader = app.reader
        region=app.issues[0]
        with submitted_digest() as excerpt:
            reader.interval_action(region,True)
            wait(lambda:p.mode=="playing")
            assert p.device.start==16*region["start_ms"] and p.device.end==16*region["end_ms"]
            wait(lambda:p.mode=="ended",40)
        assert p.frame==16*region["end_ms"]
        with wave.open(str(p.media.pcm),"rb") as w:
            w.setpos(16*region["start_ms"])
            expected_clip=w.readframes(16*(region["end_ms"]-region["start_ms"]))
        assert excerpt.hexdigest()==hashlib.sha256(expected_clip).hexdigest()
        observations["warning_output_pcm_sha256"]=excerpt.hexdigest()
        observations["warning_ms"]=[region["start_ms"],region["end_ms"],p.frame/16]
        # Play in the middle of the actual reference, then freeze the real device cursor for the second image.
        p.seek(p.media.frames//3)
        p.button.invoke()
        wait(lambda:p.mode=="playing" and p.frame>p.media.frames//3+4000)
        capture("원음 재생과 품질 경고.png")
        p.button.invoke()
        reader.warning_switch.invoke()
        capture("일시정지와 본문 읽기.png")
        reader.warning_switch.invoke()
        app.show_home()
        assert p.device is None and p.timer is None
        app.show_result()
        root.update()
        with patch("audio_player.Output",side_effect=OSError("시험용 출력 장치 연결 실패")):
            p.button.invoke()
        assert p.mode=="error" and p.times.cget("text").startswith("—") and app.result
        p.button.invoke()
        wait(lambda:p.mode=="playing")
        with patch.object(p.device,"position",side_effect=OSError("시험용 장치 시각 조회 실패")):
            wait(lambda:p.mode=="error")
        assert p.device is None and p.timer is None and p.times.cget("text").startswith("—")
        p.button.invoke()
        wait(lambda:p.mode=="playing")
        app.stop_sound()

        started=time.monotonic()
        p=open_job(LONG)
        observations["long_open_to_waveform_s"]=round(time.monotonic()-started,3)
        assert p.media and p.media.frames==59520000 and len(p.media.peaks)==2048
        for duration in (30000,30001):
            reader.interval_action(dict(start_ms=5000,end_ms=5000+duration),True)
            assert p.device.start==80000 and p.device.end==16*(5000+duration)
            wait(lambda:p.frame>80000+800)
        for start in (0, p.media.frames//2, p.media.frames-16000):
            p.seek(start)
            assert p.device.start==start
            wait(lambda:p.frame>start)
        wait(lambda:p.mode=="ended")
        observations["long_end_frame"]=p.frame
        assert p.frame==p.media.frames
        p.seek(160000)
        p.toggle()
        wait(lambda:p.frame>160000+800)
        p.toggle()
        p.canvas.focus_force()
        p.canvas.event_generate("<Right>")
        root.update()
        assert p.mode=="selected" and p.device is None and p.timer is None
        p.canvas.event_generate("<Button-1>",x=p.canvas.winfo_width()//2,y=8)
        root.update()
        assert abs(p.frame/p.media.frames-.5)<.005
        clear_request = p.request
        p=open_job(LEGACY)
        assert clear_request.is_set() and p.mode=="legacy" and p.media is None
        reader.interval_action(app.issues[0],True)
        wait(lambda:not app.busy)
        assert app.message.get().startswith("원음 재생"),app.message.get()
        app.stop_sound()
        # A late long-job summary must not repaint a different job.
        real_state=read_record(RUNS/LONG)
        real_result=json.loads((RUNS/LONG/(real_state["revision_id"]+".json")).read_bytes())
        p.load(real_state,real_result)
        cancelled=p.request
        p.load(app.state,app.result)
        dwell(.5)
        assert cancelled.is_set() and p.media is None and p.mode=="legacy"
        missing=dict(real_state,source=dict(real_state["source"],path=str(APP/"checks"/"nonexistent-input.wav")))
        p.load(missing,real_result)
        wait(lambda:p.mode=="error")
        assert p.media is None and p.button.instate(["disabled"]) and app.result and app.reader.winfo_ismapped()
        observations["checks"]=["2 distinct MP4 tracks","play pause resume seek","start to native EOF",
                                "warning interval","30000 and 30001 ms playback","62-minute seek and EOF",
                                "keyboard and pointer","device open and clock errors and retry","navigation stops output",
                                "legacy excerpt","late waveform cancellation","missing input preserves reader"]
        (EVIDENCE/"재생 측정.json").write_text(json.dumps(observations,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps(observations,ensure_ascii=False),flush=True)
    finally:
        app.close()


if __name__=="__main__":
    main()
