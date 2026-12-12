"""Check saved revisions, real GUI widgets and exports without editing approved jobs."""
import json
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from job_artifacts import read_record
from desktop_app import Desktop
from outputs import checksum
from result_screen import PAGE_SIZE, WARNINGS, speaker_name, timestamp
from runtime import APP, RUNS
from verify_basic_flow import OUT, wait
from verify_desktop import button, descendants, user
from verify_home import capture_window

EVIDENCE = APP/"checks"/"ui83"


def read(path):
    return json.loads(Path(path).read_bytes())


def main():
    EVIDENCE.mkdir(exist_ok=True,parents=True)
    root = tk.Tk()
    app = Desktop(root)

    def open_job(job):
        app.call("status",{"job_id":job},app.attach,"작업 열기")
        wait(app,lambda:app.job==job and app.result and not app.busy and app.reader.winfo_ismapped())

    def popup(action):
        action()
        root.update()
        return next(w for w in descendants(root) if isinstance(w,tk.Toplevel))

    def capture(name):
        # Give the Windows compositor and mapped child windows a complete paint cycle.
        paint_until=time.monotonic()+.35
        while time.monotonic()<paint_until:
            root.update()
            time.sleep(.015)
        capture_window(user.GetAncestor(root.winfo_id(),2)).save(EVIDENCE/name)

    def save(formats):
        win = popup(app.reader.save_dialog)
        for box in descendants(win):
            if isinstance(box,ttk.Checkbutton) and not box.instate(["disabled"]):
                if box.instate(["selected"])!=(box.cget("text").lower() in formats):
                    box.invoke()
        button(win,"저장").invoke()
        wait(app,lambda:not app.busy)

    try:
        wait(app,lambda:app.cap and not app.busy)
        app.home.show_environment()
        env=next(w for w in descendants(root) if isinstance(w,tk.Toplevel))
        labels=[w.cget("text") for w in descendants(env) if isinstance(w,tk.Label)]
        assert "Turbo" in labels and "사용 가능" in labels
        env.destroy()
        app.settings_dialog()
        wait(app,lambda:not app.busy)
        preset=next(w for w in descendants(root) if isinstance(w,tk.Toplevel))
        listing=next(w for w in descendants(preset) if isinstance(w,ttk.Combobox) and int(w.cget("width"))==25)
        listing.current(0)
        button(preset,"불러오기").invoke()
        assert app.preset and app.settings()==read(RUNS/"presets.json")[0]["settings"]
        trials = read(APP/"2단계 측정값.json")["quality_trials"]
        korean = next(t for t in trials if t["input"]=="02-한국어-두화자.wav" and t["settings"].get("align")=="word")
        others = [next(t for t in trials if t["input"]==name) for name in ("05-en_us.wav","05-ja_jp.wav")]
        for trial in [*others,korean]:
            open_job(trial["job_id"])
            if app.current_view!=trial["revision_id"]:
                app.view(trial["revision_id"])
                wait(app,lambda:app.current_view==trial["revision_id"] and not app.busy)
            reader = app.reader
            segments = read(RUNS/app.job/(app.current_view+".json"))["segments"]
            assert len(segments)<PAGE_SIZE
            for i,s in enumerate(segments):
                bounds=reader.text.tag_ranges(f"seg{i}")
                assert reader.text.get(*bounds)==s["text"]+"\n"
            contents=reader.text.get("1.0","end")
            assert all(timestamp(s["start_ms"])+" – "+timestamp(s["end_ms"])+"   ● "+speaker_name(s) in contents for s in segments)
            regions=app.issues
            assert not reader.review and sorted(reader.controls)==list(range(len(regions)))
            reader.tabs[1].invoke()
            for i,reg in enumerate(regions):
                reader.controls[i].invoke()
                words=reader.text.get("1.0","end")
                assert timestamp(reg["start_ms"])+" – "+timestamp(reg["end_ms"]) in words
                label=reader.strips[i].kind.cget("text")
                assert all((reader.gap_label(i) or WARNINGS[s["reason"]][0]) in label for s in reg["signals"])
                reader.controls[i].invoke()
            reader.tabs[0].invoke()
            reader.text.yview_moveto(0)
            print("PASS read",app.result["applied_language"],len(segments),len(regions),flush=True)
        capture("전사 결과와 품질 검토.png")
        assert any(s["reason"]=="text_repetition" for r in app.issues for s in r["signals"])
        assert any(s["reason"]=="speech_gap" for r in app.issues for s in r["signals"])
        reader.tabs[1].invoke()
        root.update()
        initial=reader.text.yview()[0]
        reader.controls[0].event_generate("<MouseWheel>",delta=-120)
        root.update()
        assert reader.text.yview()[0]>initial
        reader.text.yview_moveto(0)
        first = app.issues[0]
        reader.controls[0].invoke()
        button(reader.text,"부분 재전사…").invoke()
        root.update()
        assert app.workspace.winfo_ismapped() and app.book.select()==str(app.pages[1])
        assert (int(app.a.get()),int(app.b.get()))==(first["start_ms"],first["end_ms"])
        app.read_button.invoke()
        root.update()
        assert reader.winfo_ismapped()
        history = popup(reader.history_dialog)
        assert any(isinstance(w,ttk.Treeview) for w in descendants(history))
        history.destroy()
        small = root.geometry()
        root.geometry("780x550")
        root.update()
        assert button(reader,"결과 저장").winfo_ismapped()
        root.geometry(small)

        new = read(OUT/"jobs.json")
        open_job(new[0]["job"])
        head = app.current_view
        region_index=next(i for i,r in enumerate(app.issues) if 0<r["end_ms"]-r["start_ms"]<=30000)
        reader.tabs[1].invoke()
        wait(app,lambda:reader.player.mode=="ready")
        reader.strips[region_index].listen.invoke()
        wait(app,lambda:not app.busy)
        assert reader.player.mode=="playing" and reader.player.device is not None
        app.stop_sound()
        save(["md"])
        assert "저장 완료" in app.message.get() and app.current_view==head
        old = app.state["checkpoints"]["transcribe"]["revision_id"]
        assert old!=head
        history = popup(reader.history_dialog)
        listing = next(w for w in descendants(history) if isinstance(w,ttk.Treeview))
        listing.selection_set(old)
        button(history,"선택한 판 보기").invoke()
        wait(app,lambda:not app.busy and app.current_view==old)
        assert "이전 판" in reader.meta.cget("text")
        digest=checksum(RUNS/app.job/(old+".json"))
        save(["md"])
        assert (RUNS/app.job/(old+".md")).is_file() and "저장 완료" in app.message.get()
        save([])
        assert "저장 완료" in app.message.get() and "MD" not in app.message.get()
        conflict = RUNS/app.job/(old+".txt")
        with conflict.open("xb") as target:
            target.write(b"verification conflict")
        try:
            save(["txt"])
            assert "덮어쓸 수 없습니다" in app.message.get() and conflict.read_bytes()==b"verification conflict"
        finally:
            conflict.unlink()
        assert read(RUNS/app.job/"job.json")["revision_id"]==head and checksum(RUNS/app.job/(old+".json"))==digest
        print("PASS previous revision, JSON only and conflict",flush=True)
        open_job(new[-1]["job"])
        assert not app.result["segments"] and "전사된 발언이 없습니다" in reader.text.get("1.0","end")
        win=popup(reader.save_dialog)
        assert all(w.instate(["disabled"]) for w in descendants(win) if isinstance(w,ttk.Checkbutton))
        win.destroy()
        broken=next(s for p in RUNS.glob("*/job.json") if (s:=read_record(p.parent)).get("revision_id")
                    and Path(s["source"]["path"]).name=="시각 불연속.mp4" and s["source"].get("media_offset_ms") is None)
        open_job(broken["job_id"])
        win=popup(reader.save_dialog)
        srt=next(w for w in descendants(win) if isinstance(w,ttk.Checkbutton) and w.cget("text")=="SRT")
        assert srt.instate(["disabled","!selected"])
        win.destroy()
        print("PASS silence and unavailable video clock",flush=True)
        long_job=next(s for p in RUNS.glob("*/job.json") if (s:=read_record(p.parent))["status"]=="completed"
                      and Path(s["source"]["path"]).name=="ko-62m.wav"
                      and s["effective_settings"]["align"]=="word" and s["effective_settings"]["speakers"]!="off")
        open_job(long_job["job_id"])
        size=len(reader.entries)
        assert size>PAGE_SIZE
        previous,_,next_page=reader.pager.winfo_children()
        next_page.invoke()
        root.update()
        assert reader.page==1 and all(reader.owner[i]//PAGE_SIZE==1 for i in reader.controls)
        previous.invoke()
        assert reader.page==0
        reader.render_page((size-1)//PAGE_SIZE)
        assert next_page.instate(["disabled"])
        before=(checksum(RUNS/app.job/"job.json"),checksum(RUNS/app.job/(app.current_view+".json")))
        issues=json.dumps(app.issues,sort_keys=True)
        reader.warning_switch.invoke()
        root.update()
        assert not reader.controls and len(reader.entries)==len(app.result["segments"]) and reader.page>0
        reader.warning_switch.invoke()
        root.update()
        assert len(reader.entries)==size and json.dumps(app.issues,sort_keys=True)==issues
        assert before==(checksum(RUNS/app.job/"job.json"),checksum(RUNS/app.job/(app.current_view+".json")))
        reader.render_page(4)
        anchor=4*PAGE_SIZE+6
        root.update_idletasks()
        reader.text.yview(f"row{anchor}")
        for tab in (1,0):
            reader.tabs[tab].invoke()
            root.update()
            assert reader.page==4 and reader.text.dlineinfo(f"row{anchor}") is not None
        print("PASS 62-minute saved job, entries and pages",size,(size+PAGE_SIZE-1)//PAGE_SIZE,flush=True)
    finally:
        app.close()


if __name__=="__main__":
    main()
