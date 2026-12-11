"""Keep task children inside the CLI owner's Windows lifetime and cancel only that attempt."""
import ctypes
from ctypes import wintypes
from contextvars import ContextVar
import os
import subprocess
import sys

attempt_marker = ContextVar("attempt_marker", default=None)
_owner_job = None


class Cancelled(Exception):
    pass


def check_cancel():
    marker = attempt_marker.get()
    if marker is not None and marker.is_file():
        raise Cancelled()


def run_child(command, **kwargs):
    check_cancel()
    if attempt_marker.get() is None:
        return subprocess.run(command,**kwargs)
    if command[0]==sys.executable and sys.executable!=sys._base_executable:
        # Start the actual interpreter with the same venv, so terminate/wait owns the worker itself.
        command=[sys._base_executable,*command[1:]]
        kwargs["env"]=os.environ | {"__PYVENV_LAUNCHER__":sys.executable}
    with subprocess.Popen(command,**kwargs) as child:
        try:
            while True:
                try:
                    out,err = child.communicate(timeout=0.2)
                    check_cancel()
                    return subprocess.CompletedProcess(command,child.returncode,out,err)
                except subprocess.TimeoutExpired:
                    check_cancel()
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate()


def contain_process_tree():
    """The sole job handle lives in the owner CLI, and children inherit job membership."""
    global _owner_job
    if _owner_job is not None:
        return
    class Basic(ctypes.Structure):
        _fields_ = [("user_time",ctypes.c_int64),("job_time",ctypes.c_int64),("flags",wintypes.DWORD),
                    ("min_ws",ctypes.c_size_t),("max_ws",ctypes.c_size_t),("active",wintypes.DWORD),
                    ("affinity",ctypes.c_size_t),("priority",wintypes.DWORD),("schedule",wintypes.DWORD)]
    class Extended(ctypes.Structure):
        _fields_ = [("basic",Basic),("io",ctypes.c_uint64*6),("memory",ctypes.c_size_t*4)]
    api = ctypes.WinDLL("kernel32",use_last_error=True)
    handle = wintypes.HANDLE
    api.CreateJobObjectW.argtypes = [ctypes.c_void_p,wintypes.LPCWSTR]
    api.CreateJobObjectW.restype = handle
    api.SetInformationJobObject.argtypes = [handle,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD]
    api.AssignProcessToJobObject.argtypes = [handle,handle]
    api.CloseHandle.argtypes = [handle]
    job = api.CreateJobObjectW(None,None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = Extended()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (api.SetInformationJobObject(job,9,ctypes.byref(limits),ctypes.sizeof(limits))
            and api.AssignProcessToJobObject(job,handle(-1))):
        error = ctypes.get_last_error()
        api.CloseHandle(job)
        raise ctypes.WinError(error)
    _owner_job = job
