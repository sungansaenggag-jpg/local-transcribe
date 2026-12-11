"""Check the actual Windows launcher's message on a copy with no Python environment."""
import ctypes as C
from ctypes import wintypes as W
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from runtime import APP


def main():
    ui = C.windll.user32
    callback = C.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
    with tempfile.TemporaryDirectory(dir=APP/"checks") as tmp:
        folder = Path(tmp)/"프로그램"
        folder.mkdir()
        exe = folder/"로컬 전사.exe"
        shutil.copyfile(APP/exe.name,exe)
        shutil.copyfile(APP/"desktop.pyw",folder/"desktop.pyw")
        proc = subprocess.Popen([exe],cwd=folder)
        handles, messages = [], []
        @callback
        def match(hwnd, _):
            pid = W.DWORD()
            ui.GetWindowThreadProcessId(hwnd,C.byref(pid))
            if pid.value == proc.pid:
                handles.append(hwnd)
            return True
        @callback
        def read(hwnd, _):
            data=C.create_unicode_buffer(300)
            ui.GetWindowTextW(hwnd,data,len(data))
            messages.append(data.value)
            return True
        try:
            end=time.monotonic()+20
            while not any("검증 환경" in m for m in messages) and time.monotonic()<end:
                handles.clear()
                ui.EnumWindows(match,0)
                for hwnd in handles:
                    ui.EnumChildWindows(W.HWND(hwnd),read,0)
                time.sleep(.05)
            assert any("검증 환경" in m for m in messages),messages
            for hwnd in handles:
                ui.PostMessageW(W.HWND(hwnd),0x10,0,0)
            proc.wait(10)
            print("PASS missing Python environment dialog",flush=True)
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait()


if __name__=="__main__":
    main()
