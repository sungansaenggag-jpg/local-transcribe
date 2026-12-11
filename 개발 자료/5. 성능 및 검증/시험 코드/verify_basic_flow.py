"""Run the real desktop input and CPU paths with the project's public fixtures."""
import json
from pathlib import Path
import tempfile
import time
import tkinter as tk
from unittest.mock import patch

import runtime
from desktop_app import Desktop
from verify_desktop import APP, DATA, drop, user
from verify_home import capture_window

OUT = APP/"checks"/"ui82"


def wait(app, predicate, timeout=300):
    deadline = time.monotonic()+timeout
    while True:
        app.root.update()
        if predicate():
            return
        if time.monotonic()>deadline:
            raise AssertionError(app.message.get())
        time.sleep(.04)


def main():
    OUT.mkdir(exist_ok=True,parents=True)
    root = tk.Tk()
    app = Desktop(root)
    home = app.home
    evidence = []
    try:
        wait(app,lambda:app.cap and not app.busy)
        app.dropped(["a.wav","b.wav"])
        assert "한 개" in app.message.get() and not app.media
        drop(root,next((APP/"checks").glob("*/영상만.mp4")))
        wait(app,lambda:"오디오" in app.message.get() and not app.busy)
        assert not app.media and home.start.instate(["disabled"])
        original = app.cap
        with tempfile.TemporaryDirectory() as temp, patch.object(runtime,"MODELS",Path(temp)):
            app.ready(runtime.capabilities({}))
            app.sync_controls()
            assert not home.model["values"] and "모델이 없습니다" in app.message.get()
            assert all(item["reason"]["code"]=="MODEL_MISSING" for item in app.cap["models"].values())
        app.ready(original)
        files = [DATA/"03-한국어-모델비교.wav",next((APP/"checks").glob("*/*/*.mp3")),
                 next((APP/"checks").glob("*/*/*.m4a")),next((APP/"checks").glob("*/다중.mp4")),DATA/"04-무음.wav"]
        for i,path in enumerate(files):
            app.show_home()
            drop(root,path)
            wait(app,lambda:app.media and app.media["path"]==str(path) and not app.busy)
            app.model.set("Large-v3" if i==0 else "Turbo")
            app.align.set(i==0)
            app.speakers.set("자동" if i==0 else "끄기")
            app.language.set("일본어" if i==3 else "한국어")
            for fmt,var in app.formats.items():
                var.set(i!=0 or fmt=="md")
            if i==3:
                assert len(home.track["values"])==2 and not app.track.get()
                home.track.current(1)
            expected = app.settings()
            app.sync_controls()
            assert home.start.instate(["!disabled"])
            if i==0:
                root.update()
                capture_window(user.GetAncestor(root.winfo_id(),2)).save(OUT/"기본 전사.png")
            home.start.invoke()
            assert app.processing and app.home.winfo_ismapped()
            stages = set()
            def done():
                if app.state.get("status")=="running":
                    stages.add(app.state["stage"])
                return not app.processing and not app.busy and app.result
            wait(app,done)
            assert app.state["status"]=="completed",app.state.get("error")
            assert all(app.state["effective_settings"][k]==v for k,v in expected.items())
            expected_files = {"json",*expected["export"]} if app.result["segments"] else {"json"}
            assert set(app.state["files"])==expected_files
            assert all(Path(p).is_file() for p in app.state["files"].values())
            if i==3:
                assert app.result["track"]==2 and "インターネット" in app.result["segments"][0]["text"]
            if i==4:
                assert app.state["notice"]=="NO_SPEECH" and not app.result["segments"]
            item=dict(input=path.name,job=app.job,revision=app.current_view,settings=expected,
                      segments=len(app.result["segments"]),stages=sorted(stages))
            evidence.append(item)
            (OUT/"jobs.json").write_text(json.dumps(evidence,ensure_ascii=False,indent=2),"utf-8")
            print("PASS",path.name,app.job,stages,flush=True)
    finally:
        app.close()


if __name__=="__main__":
    main()
