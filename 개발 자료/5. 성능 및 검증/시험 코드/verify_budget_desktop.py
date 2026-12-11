"""Measure native GUI event dispatch during a 30-minute job inside the same memory limit."""
import json
import statistics
import time
import tkinter as tk

from desktop_app import Desktop, SPEAKERS
from runtime import APP
from verify_memory_budget import attach


def main():
    peak = attach(5 * 2**30)
    out = APP/"checks/endurance"
    root = tk.Tk()
    app = Desktop(root)
    intervals = []
    last = started = time.monotonic()
    stages = set()
    switched = []
    def tick():
        nonlocal last
        now = time.monotonic()
        intervals.append(now-last)
        last = now
        stage = app.state.get("stage")
        stages.add(stage)
        if stage in ("transcribe","speakers") and stage not in switched:
            page = app.pages[1 if stage == "transcribe" else 0]
            app.book.select(page)
            if app.book.select() == str(page):
                switched.append(stage)
        root.after(100,tick)
    def wait(condition, seconds):
        end = time.monotonic()+seconds
        while not condition():
            root.update()
            if time.monotonic() >= end:
                raise TimeoutError(app.message.get())
            time.sleep(.01)
    try:
        wait(lambda:app.cap and not app.busy,60)
        app.load_file(out/"ko-30m.wav")
        wait(lambda:app.media and not app.busy,60)
        app.align.set(False)
        app.speakers.set(next(label for label, val in SPEAKERS.items() if val=="auto"))
        last = started = time.monotonic()
        root.after(100,tick)
        app.start()
        assert app.job and app.processing, app.message.get()
        wait(lambda:app.job and not app.busy and not app.processing,3600)
        state = app.state
        assert state.get("status") in ("completed","partial","failed"), app.message.get()
        assert state.get("effective_settings",{}).get("speakers") == "auto"
        if state["status"] in ("completed","partial"):
            assert state["files"].get("json") and state["checkpoints"].get("transcribe")
        row = dict(job=app.job, status=state.get("status"), error=state.get("error"),
                   limit=5*2**30, peak_job_commit=peak(), elapsed_s=round(time.monotonic()-started,3),
                   tick_goal_ms=100, ticks=len(intervals), tick_p95_ms=round(statistics.quantiles(intervals,n=100)[94]*1000,2),
                   tick_max_ms=round(max(intervals)*1000,2), stages=sorted(s for s in stages if s),
                   ticks_over_one_second=sum(dt>1 for dt in intervals), successful_tab_switches=switched,
                   optional=state.get("optional_stages"),files=state.get("files"))
        (out/"budget-desktop-long.json").write_text(json.dumps(row,indent=2),"utf-8")
        print(row, flush=True)
    finally:
        app.close()


if __name__=="__main__":
    main()
