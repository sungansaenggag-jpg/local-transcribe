"""Same GUI, data and instrumentation on the approved and current builds, in fresh processes."""
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

LONG = "79539276-87c3-4bc2-8b43-579792ebaa51"
EVIDENCE = Path(__file__).resolve().parent / "문서" / "8.4 파형과 재생"


def observe(overlay):
    if overlay:
        sys.path.insert(0, overlay)
    import tkinter as tk
    from desktop_app import Desktop
    from verify_desktop import measure
    measure(os.getpid())
    start = time.monotonic()
    root = tk.Tk()
    app = Desktop(root)
    def wait(condition, timeout=60):
        until = time.monotonic() + timeout
        while not condition():
            root.update()
            time.sleep(.005)
            assert time.monotonic() < until, app.message.get()
    try:
        wait(lambda: app.cap and not app.busy)
        startup = time.monotonic() - start
        idle_until = time.monotonic() + 30
        wait(lambda: time.monotonic() >= idle_until)
        idle = measure(os.getpid())
        gaps = []
        last = time.monotonic()
        def beat():
            nonlocal last
            now = time.monotonic()
            gaps.append(1000*(now-last))
            last = now
            root.after(100, beat)
        root.after(100, beat)
        app.call("status", dict(job_id=LONG), app.attach, "작업 열기")
        wait(lambda: app.job == LONG and app.result and not app.busy)
        if not overlay:
            player = app.reader.player
            wait(lambda: player.mode == "ready")
            player.seek(player.media.frames // 2)
            player.toggle()
            wait(lambda: player.mode == "playing" and player.frame > player.media.frames//2+1600)
        app.reader.text.yview_scroll(3, "units")
        app.reader.render_page(1)
        for direction in [1,1,-1,-1]*2:
            app.reader.text.yview_scroll(direction,"units")
            until = time.monotonic()+1
            wait(lambda: time.monotonic()>=until)
        info = measure(os.getpid())
        return dict(startup_s=round(startup,3), idle_30s_mib=idle["working_mib"],
                    long_working_mib=info["working_mib"], long_peak_mib=info["peak_mib"],
                    heartbeat_p95_ms=round(statistics.quantiles(gaps,n=100,method="inclusive")[94],1),
                    heartbeat_max_ms=round(max(gaps),1), samples=len(gaps))
    finally:
        app.close()


def transcription_memory():
    from verify_tree_memory import processes, sample
    peak = count = checks = 0
    with subprocess.Popen([sys.executable,"-X","utf8","-B","verify_home.py","--transcribe"],
                          stdout=subprocess.PIPE, encoding="utf-8") as proc:
        while proc.poll() is None:
            family = sample(processes(),proc.pid)
            total = sum(working for working, _ in family)
            if total > peak:
                peak, count = total, len(family)
            checks += 1
            time.sleep(.25)
        output = proc.stdout.read()
        if proc.returncode or "PASS home transcribe" not in output:
            raise RuntimeError(output or proc.returncode)
    result = dict(peak_working_sum_mib=round(peak/2**20,2),processes_at_peak=count,
                  samples=checks,step_seconds=.25,gui_output=output.strip())
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE/"전사 포함 측정.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    print(result,flush=True)


if __name__ == "__main__":
    if sys.argv[1:]==["--transcription"]:
        transcription_memory()
    elif len(sys.argv)>1:
        print(json.dumps(observe(sys.argv[1] if sys.argv[1]!="current" else None)))
    else:
        EVIDENCE.mkdir(parents=True,exist_ok=True)
        results = []
        with tempfile.TemporaryDirectory() as folder:
            # The unaffected runtime, parts and runs stay in their approved locations.
            for name in ("desktop_app.py","result_screen.py","home_screen.py","home_art.py","home_art.png"):
                data = subprocess.check_output(["git","show","ea3a3d1:"+name])
                (Path(folder)/name).write_bytes(data)
            for _ in range(3):
                for version, imports in (("ea3a3d1",folder),("8.4","current")):
                    row = json.loads(subprocess.check_output([sys.executable,"-X","utf8","-B",__file__,imports]))
                    results.append(dict(version=version,**row))
                    print(results[-1],flush=True)
                    (EVIDENCE/"자원 측정.json").write_text(json.dumps(results,indent=2),encoding="utf-8")
