"""Retest the 62-minute budget with only the actual desktop and a Tk event callback loaded."""
import json
from pathlib import Path
import sys
import time
import tkinter as tk

from desktop_app import Desktop
from verify_memory_budget import attach


def run(source, target):
    limit=5*2**30
    peak=attach(limit)
    samples=[]
    app=Desktop(tk.Tk())
    phase="ready"
    started=None
    def poll():
        nonlocal phase,started
        if phase=="ready" and app.cap and not app.busy:
            app.load_file(str(source))
            phase="media"
        elif phase=="media" and app.media and not app.busy:
            app.align.set(True)
            app.start()
            started=time.monotonic()
            phase="running"
        elif phase=="running":
            if not samples or samples[-1][0]!=app.state.get("stage"):
                samples.append([app.state.get("stage"),peak()])
            if not app.processing and not app.busy and app.state.get("status") in ("completed","partial","failed"):
                s=app.state
                row=dict(job=app.job,status=s["status"],error=s.get("error"),limit=limit,peak=peak(),
                         settings=s["effective_settings"],elapsed=round(time.monotonic()-started,2),
                         checkpoints=list(s["checkpoints"]),formats=list(s["files"]),stage_observations=samples)
                target.write_text(json.dumps(row,ensure_ascii=False,indent=2),"utf-8")
                print(row,flush=True)
                app.close()
                return
        app.root.after(200,poll)
    app.root.after(200,poll)
    app.root.mainloop()
    assert target.is_file() and json.loads(target.read_bytes())["status"]=="completed"


if __name__=="__main__":
    run(Path(sys.argv[1]),Path(sys.argv[2]))
