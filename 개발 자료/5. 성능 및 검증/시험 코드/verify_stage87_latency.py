"""Compare the approved and final desktop in fresh processes with the same Tk, fixtures and settings."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from runtime import APP

BASELINE = "d98264d"
OUT = APP / "문서/8.7 최종 통합 검증/측정/응답과 유휴.json"


def ready_sample(overlay, started):
    if overlay:
        sys.path.insert(0, overlay)
    import tkinter as tk
    from desktop_app import Desktop
    from verify_basic_flow import wait
    from verify_desktop import measure

    app = Desktop(tk.Tk())
    try:
        wait(app, lambda: app.cap and not app.busy and app.home.winfo_ismapped())
        ready_s = time.perf_counter() - started
        deadline = time.perf_counter() + 30
        while time.perf_counter() < deadline:
            app.root.update()
            time.sleep(.02)
        return dict(ready_s=round(ready_s, 3), idle_working_mib=measure(os.getpid())["working_mib"])
    finally:
        app.close()


def run():
    rows = []
    with tempfile.TemporaryDirectory(dir=APP/"checks/stage87") as folder:
        prior = Path(folder)
        for name in ("desktop_app.py","auxiliary_ui.py","result_screen.py","audio_player.py","review_ui.py",
                     "home_screen.py","home_art.py","home_art.png","local-transcribe.ico","windows_chrome.py"):
            (prior/name).write_bytes(subprocess.check_output(["git","show",BASELINE+":"+name], cwd=APP))
        for repetition in range(3):
            for version, overlay in ((BASELINE, folder), ("working", "")):
                started = time.perf_counter()
                ready = subprocess.check_output([sys.executable,"-X","utf8","-B",__file__,"ready",overlay,str(started)], cwd=APP)
                nav = subprocess.check_output([sys.executable,"-X","utf8","-B",APP/"verify_design_latency.py",
                                               overlay or "current"], cwd=APP)
                rows.append(dict(version=version, repetition=repetition+1, **json.loads(ready), **json.loads(nav)))
                OUT.write_text(json.dumps(rows,indent=2),"utf-8")
                print(version,repetition+1,rows[-1],flush=True)


if __name__=="__main__":
    if sys.argv[1:2]==["ready"]:
        print(json.dumps(ready_sample(sys.argv[2],float(sys.argv[3]))))
    else:
        run()
