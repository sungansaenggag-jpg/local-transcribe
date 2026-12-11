"""Regression checks for the stage 8.1 home and its links to the approved desktop."""
import ctypes as C
from ctypes import wintypes as W
import struct
import sys
import time
import tkinter as tk
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from home_art import PANEL, INPUT
from desktop_app import Desktop
from verify_desktop import DATA, APP, drop, user


def capture_window(hwnd):
    """Print just this HWND, including the real system caption and excluding the shadow."""
    hwnd = W.HWND(hwnd)
    rect = W.RECT()
    assert user.GetWindowRect(hwnd,C.byref(rect))
    width,height = rect.right-rect.left, rect.bottom-rect.top
    gdi = C.windll.gdi32
    user.GetWindowDC.restype = W.HDC
    gdi.CreateCompatibleDC.restype = W.HDC
    gdi.CreateCompatibleBitmap.restype = W.HBITMAP
    gdi.SelectObject.restype = W.HANDLE
    source = W.HDC(user.GetWindowDC(hwnd))
    dc = W.HDC(gdi.CreateCompatibleDC(source))
    bitmap = W.HBITMAP(gdi.CreateCompatibleBitmap(source,width,height))
    prior = W.HANDLE(gdi.SelectObject(dc,bitmap))
    try:
        assert user.PrintWindow(hwnd,dc,2)
        gdi.SelectObject(dc,prior)
        info = C.create_string_buffer(struct.pack("<IiiHHIIiiII",40,width,-height,1,32,0,0,0,0,0,0))
        pixels = C.create_string_buffer(width*height*4)
        assert gdi.GetDIBits(dc,bitmap,0,height,pixels,info,0)==height
        frame = Image.frombytes("RGB",(width,height),pixels.raw,"raw","BGRX")
        visible = W.RECT()
        if C.windll.dwmapi.DwmGetWindowAttribute(hwnd,9,C.byref(visible),C.sizeof(visible))==0:
            return frame.crop((visible.left-rect.left,visible.top-rect.top,
                               visible.right-rect.left,visible.bottom-rect.top))
        return frame
    finally:
        gdi.SelectObject(dc,prior)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(dc)
        user.ReleaseDC(hwnd,source)


def verify(scale, transcribe=False):
    root = tk.Tk()
    if scale:
        root.tk.call("tk","scaling",scale*96/72)
    app = Desktop(root)
    home = app.home

    def wait(predicate):
        deadline = time.monotonic()+40
        while time.monotonic()<deadline:
            root.update()
            if predicate():
                return
            time.sleep(.025)
        raise AssertionError(app.message.get())

    def capture(name):
        root.update()
        image = capture_window(user.GetAncestor(root.winfo_id(),2))
        output = APP/"checks"/"ui81-captures"
        output.mkdir(exist_ok=True,parents=True)
        image.save(output/name)

    try:
        wait(lambda:app.cap and not app.busy)
        assert home.winfo_ismapped() and not app.workspace.winfo_ismapped()
        assert app.settings()==dict(model="turbo",language="ko",align="off",speakers="off",export=["txt","md","srt"])
        assert home.start.instate(["disabled"]) and home.json.get()
        assert "CPU" in home.environment.cget("text")
        hwnd = W.HWND(user.GetAncestor(root.winfo_id(),2))
        assert user.SendMessageW(hwnd,0x7f,1,0)  # WM_GETICON, ICON_BIG
        assert not home.canvas.find_withtag("panel") and home.canvas.cget("background")==PANEL
        root.state("zoomed")
        wait(lambda:root.state()=="zoomed" and root.winfo_width()>=root.winfo_screenwidth()*.93
             and home.body.winfo_width()>root.winfo_width()*.93)
        root.state("normal")
        root.iconify()
        wait(lambda:root.state()=="iconic")
        root.deiconify()
        wait(lambda:root.state()=="normal" and home.winfo_viewable())
        if scale is None:
            capture("개선 기본 창.png")
        # The editable area must remain tall enough for the font inside the sliced border.
        y = home.model.winfo_height()//2
        assert all("textarea" in home.model.identify(home.px(48),y+home.px(offset)) for offset in (-5,0,5))
        # Exercise the actual dropdown, including its Tk popdown palette.
        root.focus_force()
        root.update()
        assert home.model.instate(["readonly","!disabled"])
        home.model.event_generate("<Button-1>",x=home.model.winfo_width()-home.px(21),y=y)
        popup = root.tk.call("ttk::combobox::PopdownWindow",str(home.model))
        wait(lambda:int(root.tk.call("winfo","ismapped",popup)))
        listing = popup+".f.l"
        assert str(root.tk.call(listing,"cget","-background"))==INPUT
        root.tk.call("ttk::combobox::Unpost",str(home.model))
        root.update()
        audio = DATA/"03-한국어-모델비교.wav"
        with patch("desktop_app.filedialog.askopenfilename",return_value=str(audio)):
            home.pick.invoke()
        wait(lambda:app.media and not app.busy)
        assert home.start.instate(["!disabled"]) and home.file_hint.cget("text")==audio.name
        if scale is None:
            home.model.set("Large-v3")
            home.speaker.set("자동")
            home.align.invoke()
            for check in home.checks[1:]:
                check.invoke()
            assert app.settings()==dict(model="large-v3",language="ko",align="word",speakers="auto",export=["md"])
            root.focus_set()
            capture("파일 선택 후.png")
            home.model.set("Turbo")
            home.speaker.set("끄기")
            home.align.invoke()
            for check in home.checks[1:]:
                check.invoke()
        if transcribe:
            home.start.invoke()
            deadline=time.monotonic()+300
            while app.processing or app.busy or not app.result:
                root.update()
                assert time.monotonic()<deadline,app.message.get()
                time.sleep(.04)
            assert app.reader.winfo_ismapped() and app.state["status"]=="completed"
            assert set(app.state["files"])=={"json","txt","md","srt"}
            assert all(Path(p).is_file() for p in app.state["files"].values())
            assert app.result["segments"] and app.result["applied_language"]=="ko"
            print("PASS home transcribe",app.job,len(app.result["segments"]),app.state["status"],flush=True)
            app.show_home()
            root.update()
        home.align.invoke()
        assert app.settings()["align"]=="word"
        home.align.invoke()
        for check in home.checks:
            check.invoke()
        assert app.settings()["export"]==[]
        for check in home.checks:
            check.invoke()
        home.model.set("Large-v3")
        home.language.set("일본어")
        home.speaker.set("2명")
        assert app.settings()==dict(model="large-v3",language="ja",align="off",speakers=2,export=["txt","md","srt"])
        app.show_workspace()
        root.update()
        assert app.book.winfo_ismapped() and len(app.book.tabs())==3
        app.show_home()
        root.update()
        video = next((APP/"checks").glob("*/다중.mp4"))
        drop(root,video)
        wait(lambda:app.media and app.media["path"]==str(video) and not app.busy)
        assert len(home.track["values"])==2 and home.track.winfo_ismapped() and home.start.instate(["disabled"])
        home.track.current(1)
        wait(lambda:home.start.instate(["!disabled"]))
        app.settings_dialog()
        wait(lambda:any(isinstance(w,tk.Toplevel) for w in root.winfo_children()))
        dialog=next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
        dialog.destroy()
        root.geometry("780x550")
        root.update()
        root.geometry("550x420")
        root.update()
        assert home.scroll.winfo_ismapped()
        root.focus_force()
        home.start.focus_set()
        root.update()
        y = home.start.winfo_rooty()-home.canvas.winfo_rooty()
        assert 0<=y and y+home.start.winfo_height()<=home.canvas.winfo_height(), (scale,y)
        home.canvas.yview_moveto(1)
        root.update()
        assert home.environment.winfo_rooty()+home.environment.winfo_height()<=root.winfo_rooty()+root.winfo_height()
        print("PASS",scale or "system", "window",root.winfo_width(),root.winfo_height(),flush=True)
    finally:
        app.close()


if __name__=="__main__":
    scales = [float(arg) for arg in sys.argv[1:] if arg!="--transcribe"]
    verify(scales[0] if scales else None, "--transcribe" in sys.argv)
