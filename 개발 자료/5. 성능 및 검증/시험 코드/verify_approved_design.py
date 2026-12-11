import json
import os
import sys
import time
import tkinter as tk
from tkinter import font as tkfont
import ctypes
from pathlib import Path
from job_artifacts import read_record
from desktop_app import Desktop
from verify_home import capture_window
from verify_desktop import user, descendants, button, measure
from verify_basic_flow import wait
from runtime import APP,RUNS
OUT=APP/"문서"/"승인 디자인 구현"
OUT.mkdir(exist_ok=True)
scale=float(sys.argv[1]) if len(sys.argv)>1 else 1
root=tk.Tk()
root.tk.call("tk","scaling",scale*96/72)
app=Desktop(root)
def settle():
    until=time.monotonic()+.18
    while time.monotonic()<until:
        root.update()
        time.sleep(.01)
def snap(name,win=None):
    settle()
    if win:
        from windows_chrome import work_area
        left,top,right,bottom=work_area(root)
        assert win.winfo_width()<=right-left and win.winfo_height()<=bottom-top,(name,win.winfo_geometry())
    if scale==1:
        target=win or root
        capture_window(user.GetAncestor(target.winfo_id(),2)).save(OUT/(name+".png"))
def open_job(prefix):
    state=read_record(next(RUNS.glob(prefix+"*/job.json")).parent)
    app.attach(state)
    if state.get("revision_id"):
        wait(app,lambda:app.result and app.current_view==state["revision_id"] and not app.busy)
def run():
    wait(app,lambda:app.cap and not app.busy)
    snap("01a 파일 선택 전")
    app.load_file(str((APP.parent/"검증/시험 음성/03-한국어-모델비교.wav").resolve()))
    wait(app,lambda:app.media and not app.busy)
    app.align.set(True)
    snap("01 기본 전사")
    assert "원본 트랙" in app.home.source_detail.cget("text")
    open_job("c239bf17")
    reader=app.reader
    wait(app,lambda:reader.player.mode=="ready")
    reader.player.seek(12*16000)
    reader.player.toggle()
    wait(app,lambda:reader.player.frame>12.4*16000)
    reader.player.toggle()
    assert reader.player.mode=="paused" and reader.player.painted>0
    snap("02 전사 결과")
    assert reader.player.canvas.find_withtag("review_marker")
    reader.warning_switch.invoke()
    assert not reader.player.canvas.find_withtag("review_marker")
    reader.warning_switch.invoke()
    assert reader.player.canvas.find_withtag("review_marker")
    from verify_auxiliary import modal
    from tkinter import ttk
    ready=lambda:not app.busy and not app.processing
    open_job("e73378d1")
    app.reader.advanced(1)
    wait(app,lambda:reader.player.media and ready())
    region=app.issues[0]
    app.regions.selection_set("0")
    settle()
    assert app.valid_range()==dict(start_ms=region["start_ms"],end_ms=region["end_ms"])
    snap("검토 목록 선택")
    app.review_ui.start_entry.variable.set("00:00.000")
    assert not app.regions.selection()
    app.review_ui.end_entry.variable.set("00:00.350")
    assert app.stop_button.instate(["disabled"])
    app.play()
    wait(app,lambda:reader.player.mode=="playing",4)
    wait(app,lambda:reader.player.mode=="ended" and app.stop_button.instate(["disabled"]),4)
    app.review_ui.end_entry.variable.set("00:30.001")
    assert not app.valid_range()
    app.review_ui.end_entry.variable.set("00:30.000")
    assert app.valid_range()
    app.candidate_key.set(next(k for k,cid in app.candidate_names.items() if cid.startswith("04aa0020")))
    app.load_candidate()
    wait(app,lambda:app.proposal and ready())
    assert app.proposal["comparison"]["after"] in app.review_ui.boxes[1][2].get("1.0","end")
    assert app.apply_button.instate(["disabled"]) and "기준 판" in app.review_ui.reason.cget("text")
    def size(width,height):
        root.geometry(f"{round(width*scale)}x{round(height*scale)}")
        settle()
    size(1000,790)
    panes=[v[0] for v in app.review_ui.boxes]
    assert panes[0].winfo_rooty()==panes[1].winfo_rooty()
    snap("03 품질 검토")
    size(736,760)
    assert panes[0].winfo_rooty()<panes[1].winfo_rooty()
    snap("03b 품질 검토 좁은 창")
    assert app.review_ui.reason.winfo_ismapped()
    assert app.review_ui.start_entry.winfo_height()>=abs(app.home.mono()[1])
    app.reader.history_dialog()
    win=modal(app);snap("변경 이력",win)
    assert any(isinstance(w,ttk.Treeview) for w in descendants(win))
    win.destroy()
    app.settings_dialog();wait(app,ready)
    win=modal(app);snap("세부 설정과 프리셋",win);win.destroy()
    app.home.show_environment()
    win=modal(app);snap("실행 환경",win);win.destroy()
    app.open_jobs();wait(app,ready)
    win=modal(app);snap("이전 작업",win);win.destroy()
    app.reconnect(app.state)
    win=modal(app);snap("원음 다시 연결",win);win.destroy()
    reader.save_dialog();win=modal(app);snap("결과 저장",win);win.destroy()
    from review_ui import clock,milliseconds
    for ms in (1,59999,60000,3600000,3720000):
        assert milliseconds(clock(ms))==ms
    assert all(milliseconds(value) is None for value in ("", "0.3", "00:60.000","-01:00.000"))
    page=app.review_ui
    start=page.start_entry
    label=next(w for w in start.master.winfo_children() if isinstance(w,tk.Label) and w.cget("text")=="시작")
    def baseline(w,font):
        return w.winfo_rooty()+(w.winfo_height()-font.metrics("linespace"))/2+font.metrics("ascent")
    korean=tkfont.Font(root=root,font=label.cget("font"))
    mono=tkfont.Font(root=root,font=start.cget("font"))
    assert mono.measure("00:18.000")==mono.measure("59:59.999")
    dy=round(abs(baseline(start,mono)-baseline(label,korean)),2)
    assert dy<=max(4,round(3*scale)),dy
    size(520,520)
    assert page.listen_row.winfo_rootx()+page.listen_row.winfo_width()<=root.winfo_rootx()+root.winfo_width()
    app.show_home();settle()
    assert app.home.narrow and app.home.scroll.winfo_ismapped()
    assert app.home.gear.winfo_rootx()+app.home.gear.winfo_width()<=root.winfo_rootx()+root.winfo_width()
    dpi=ctypes.windll.user32.GetDpiForWindow(user.GetAncestor(root.winfo_id(),2))
    evidence=dict(scale=scale,windows_window_dpi=dpi,tk_dpi=round(root.winfo_fpixels("1i"),2),
                  baseline_offset_px=dy,mono_width_px=mono.measure("59:59.999"),
                  korean_linespace_px=korean.metrics("linespace"),mono_linespace_px=mono.metrics("linespace"),
                  side_by_side=1000,stacked=736,narrow=520)
    (OUT/f"배율 {round(scale*100)}.json").write_text(json.dumps(evidence,indent=2),"utf-8")
    print(evidence)

try:
    run()
    print("PASS",scale,flush=True)
finally:
    app.close()
