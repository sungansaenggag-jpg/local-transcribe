"""Compare the same saved job and dialog sequence in fresh Windows GUI processes."""
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
from job_artifacts import read_record

BASE="013bfcf"
JOB="79539276-87c3-4bc2-8b43-579792ebaa51"

def sample(overlay):
    if overlay: sys.path.insert(0,overlay)
    import tkinter as tk
    from desktop_app import Desktop
    from verify_desktop import measure
    from runtime import RUNS
    root=tk.Tk()
    app=Desktop(root)
    def wait(check,seconds=90):
        deadline=time.monotonic()+seconds
        while True:
            root.update()
            if check():return
            if time.monotonic()>deadline:raise TimeoutError(app.message.get())
            time.sleep(.005)
    def dwell(seconds):
        end=time.monotonic()+seconds
        wait(lambda:time.monotonic()>=end)
    intervals=[]
    last=time.perf_counter()
    def beat():
        nonlocal last
        now=time.perf_counter()
        intervals.append((now-last)*1000)
        last=now
        root.after(100,beat)
    try:
        wait(lambda:app.cap and not app.busy)
        last=time.perf_counter()
        root.after(100,beat)
        app.attach(read_record(RUNS/JOB))
        wait(lambda:app.reader and app.reader.player.mode=="ready")
        app.reader.player.seek(app.reader.player.media.frames//2)
        app.reader.player.toggle()
        wait(lambda:app.reader.player.mode=="playing")
        app.reader.render_page(1)
        for i in range(8):
            app.reader.text.yview_scroll(1 if i%2 else -1,"units")
            dwell(.5)
        app.stop_sound()
        before=measure(os.getpid())["working_mib"]
        for _ in range(10):
            app.reader.history_dialog()
            root.update()
            root.grab_current().winfo_toplevel().destroy()
            dwell(.1)
        after=measure(os.getpid())
        return dict(ticks=len(intervals),p95_ms=round(statistics.quantiles(intervals,n=100,method="inclusive")[94],2),
                    max_ms=round(max(intervals),2),over_1s=sum(x>1000 for x in intervals),
                    before_dialogs_mib=before,after_dialogs_mib=after["working_mib"],peak_mib=after["peak_mib"])
    finally:app.close()

if __name__=="__main__":
    if len(sys.argv)>1:
        print(json.dumps(sample(None if sys.argv[1]=="current" else sys.argv[1])))
    else:
        from runtime import APP
        out=APP/"문서/승인 디자인 구현/전후 응답 측정.json"
        with tempfile.TemporaryDirectory() as temp:
            overlay=Path(temp)
            for name in ("desktop_app.py","home_screen.py","home_art.py","home_art.png","local-transcribe.ico",
                         "result_screen.py","audio_player.py","windows_chrome.py","auxiliary_ui.py"):
                (overlay/name).write_bytes(subprocess.check_output(["git","show",BASE+":"+name]))
            records=[]
            for _ in range(3):
                for target,source in ((BASE,temp),("개선본","current")):
                    row=json.loads(subprocess.check_output([sys.executable,"-X","utf8","-B",__file__,source],timeout=160))
                    records.append(dict(version=target,**row))
                    out.write_text(json.dumps(records,ensure_ascii=False,indent=2),"utf-8")
                    print(records[-1],flush=True)
