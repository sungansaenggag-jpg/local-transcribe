"""Cancel and resume a 30-minute GUI job at its durable checkpoint in the relocated installation."""
from pathlib import Path
import json
import os
import socket
import sys
import tkinter as tk

from desktop_app import Desktop
from outputs import checksum
from runtime import APP
from verify_basic_flow import wait
from verify_memory_budget import attach


def main(source, destination):
    peak = attach(5*2**30)
    def expect_blocked():
        try:
            socket.getaddrinfo("localhost", 80)
        except PermissionError as exc:
            assert "stage87" in str(exc)
        else:
            raise RuntimeError("Python offline guard missing")
    expect_blocked()
    assert source.is_file() and APP.is_relative_to(destination.parents[2]/"checks/stage87")
    app = Desktop(tk.Tk())
    try:
        wait(app,lambda:app.cap and not app.busy)
        app.load_file(str(source))
        wait(app,lambda:app.media and not app.busy)
        app.speakers.set("자동")
        app.start()
        wait(app,lambda:app.state.get("stage")=="speakers" and app.state.get("checkpoints",{}).get("transcribe"),2400)
        job=app.job
        checkpoint=app.state["checkpoints"]["transcribe"].copy()
        app.cancel()
        wait(app,lambda:not app.busy and not app.processing and app.state.get("status")=="cancelled" and app.result,180)
        assert checksum(checkpoint["json"])==checkpoint["sha256"]
        old_files={k:(p,checksum(p)) for k,p in app.state["files"].items()}
    finally:
        app.close()
    app=Desktop(tk.Tk())
    try:
        wait(app,lambda:app.cap and not app.busy)
        app.call("status",dict(job_id=job),app.attach,"작업 열기")
        wait(app,lambda:app.current_view==checkpoint["revision_id"] and not app.busy)
        app.resume()
        wait(app,lambda:not app.busy and not app.processing and app.state.get("status")=="completed" and app.result,2400)
        assert app.state["checkpoints"]["transcribe"]==checkpoint
        assert all(checksum(p)==h for p,h in old_files.values())
        assert app.result["duration_ms"]==1800000 and app.result["speaker_turns"]
        p=app.reader.player
        wait(app,lambda:p.mode=="ready")
        p.toggle()
        wait(app,lambda:p.frame>1600)
        frame=p.frame
        app.stop_sound()
        evidence=dict(job=job,base=checkpoint["revision_id"],revision=app.current_view,
                      draft_files_preserved=list(old_files),settings=app.state["effective_settings"],
                      final_files=list(app.state["files"]),resumed_checkpoint=True,
                      peak_commit=peak(),played_frame=frame,segments=len(app.result["segments"]),
                      python_socket_guard=True,python_process_logs=len(list(Path(os.environ["STAGE87_GUARD_LOGS"]).glob("*.txt"))))
        (destination/"다른 경로 30분 취소와 재개.json").write_text(json.dumps(evidence,ensure_ascii=False,indent=2),"utf-8")
        print(evidence,flush=True)
    finally:
        app.close()


if __name__=="__main__":
    main(Path(sys.argv[1]),Path(sys.argv[2]))
