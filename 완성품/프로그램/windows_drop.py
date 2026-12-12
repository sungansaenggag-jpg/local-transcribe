"""Explorer file drops for the native Tk top-level. Keep the callback alive until teardown."""
import ctypes as C
from ctypes import wintypes as W


def enable_drop(root,enqueue):
    """enqueue must only hand off plain paths; calling Tcl inside WNDPROC is unsafe."""
    shell=C.windll.shell32
    user=C.windll.user32
    user.GetAncestor.argtypes=[W.HWND,W.UINT]
    user.GetAncestor.restype=W.HWND
    hwnd=user.GetAncestor(root.winfo_id(),2)
    pointer=C.c_ssize_t
    proc_type=C.WINFUNCTYPE(pointer,W.HWND,W.UINT,W.WPARAM,W.LPARAM)
    setter=user.SetWindowLongPtrW
    setter.argtypes=[W.HWND,C.c_int,pointer]
    setter.restype=pointer
    user.CallWindowProcW.argtypes=[pointer,W.HWND,W.UINT,W.WPARAM,W.LPARAM]
    user.CallWindowProcW.restype=pointer
    shell.DragQueryFileW.argtypes=[W.HANDLE,W.UINT,W.LPWSTR,W.UINT]
    shell.DragFinish.argtypes=[W.HANDLE]
    shell.DragAcceptFiles.argtypes=[W.HWND,W.BOOL]

    @proc_type
    def callback(window,msg,wparam,lparam):
        if msg==0x233:  # WM_DROPFILES
            try:
                count=shell.DragQueryFileW(wparam,0xffffffff,None,0)
                paths=[]
                for i in range(count):
                    size=shell.DragQueryFileW(wparam,i,None,0)+1
                    buf=C.create_unicode_buffer(size)
                    shell.DragQueryFileW(wparam,i,buf,size)
                    paths.append(buf.value)
                enqueue(paths)
            finally:
                shell.DragFinish(wparam)
            return 0
        return user.CallWindowProcW(previous,window,msg,wparam,lparam)

    previous=setter(hwnd,-4,C.cast(callback,C.c_void_p).value)
    if not previous:
        raise C.WinError()
    shell.DragAcceptFiles(hwnd,True)
    def close():
        shell.DragAcceptFiles(hwnd,False)
        setter(hwnd,-4,previous)
        return callback
    return close
