"""Style the existing Windows frame without replacing its native controls."""
import ctypes as C
from ctypes import wintypes as W
from pathlib import Path


class MonitorInfo(C.Structure):
    _fields_=[("size",W.DWORD),("monitor",W.RECT),("work",W.RECT),("flags",W.DWORD)]


def work_area(parent):
    user=C.windll.user32
    user.MonitorFromWindow.argtypes=[W.HWND,W.DWORD]
    user.MonitorFromWindow.restype=W.HANDLE
    user.GetMonitorInfoW.argtypes=[W.HANDLE,C.POINTER(MonitorInfo)]
    monitor=user.MonitorFromWindow(parent.winfo_id(),2)
    info=MonitorInfo()
    info.size=C.sizeof(info)
    if user.GetMonitorInfoW(monitor,C.byref(info)):
        r=info.work
        return r.left,r.top,r.right,r.bottom
    return 0,0,parent.winfo_screenwidth(),parent.winfo_screenheight()


def finish_dialog(win, parent):
    """Keep a modal window near its owner and use the system's real caption."""
    win.update_idletasks()
    x = parent.winfo_rootx() + (parent.winfo_width()-win.winfo_reqwidth())//2
    y = parent.winfo_rooty() + (parent.winfo_height()-win.winfo_reqheight())//2
    left,top,right,bottom=work_area(parent)
    x=max(left+6,min(x,right-win.winfo_reqwidth()-10))
    y=max(top+6,min(y,bottom-win.winfo_reqheight()-48))
    win.geometry(f"+{x}+{y}")
    set_window_chrome(win)


def set_window_chrome(root):
    icon = str(Path(__file__).with_name("local-transcribe.ico"))
    root.iconbitmap(default=icon)
    root.iconbitmap(icon)
    user = C.windll.user32
    user.GetAncestor.argtypes = [W.HWND, W.UINT]
    user.GetAncestor.restype = W.HWND
    hwnd = user.GetAncestor(root.winfo_id(), 2)
    # Keep the Windows caption colors when the system's high-contrast mode is on.
    class HighContrast(C.Structure):
        _fields_ = [("size", W.UINT), ("flags", W.DWORD), ("scheme", W.LPWSTR)]
    contrast = HighContrast()
    contrast.size = C.sizeof(contrast)
    if user.SystemParametersInfoW(0x0042, contrast.size, C.byref(contrast), 0) and contrast.flags & 1:
        return
    set_attribute = C.windll.dwmapi.DwmSetWindowAttribute
    set_attribute.argtypes = [W.HWND, W.DWORD, C.c_void_p, W.DWORD]
    # Older builds can decline these optional attributes and retain their system frame.
    for attribute, value in ((20, 1), (35, 0x231F1E), (36, 0xF5F5F5)):
        color = W.DWORD(value)
        set_attribute(hwnd, attribute, C.byref(color), C.sizeof(color))
