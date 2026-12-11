"""Supervise only the native Windows process tree created for this GPU attempt."""
import ctypes as C
from ctypes import wintypes as W
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import subprocess
import time

from execution import check_cancel
from locking import locked
from runtime import Problem

kernel = C.WinDLL("kernel32", use_last_error=True)


def api(name, result, *args):
    f = getattr(kernel, name)
    f.restype, f.argtypes = result, args
    return f


create = api("CreateJobObjectW", W.HANDLE, C.c_void_p, W.LPCWSTR)
assign = api("AssignProcessToJobObject", W.BOOL, W.HANDLE, W.HANDLE)
query = api("QueryInformationJobObject", W.BOOL, W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.c_void_p)
terminate = api("TerminateJobObject", W.BOOL, W.HANDLE, W.UINT)
wait_handle = api("WaitForSingleObject", W.DWORD, W.HANDLE, W.DWORD)
get_exit = api("GetExitCodeProcess", W.BOOL, W.HANDLE, C.POINTER(W.DWORD))
close = api("CloseHandle", W.BOOL, W.HANDLE)


class Accounting(C.Structure):
    _fields_ = [("times", C.c_int64*4), ("faults",W.DWORD), ("total",W.DWORD),
                ("active",W.DWORD), ("terminated",W.DWORD)]


def checked(value):
    if not value:
        raise C.WinError(C.get_last_error())
    return value


def active(job):
    data = Accounting()
    checked(query(job,1,C.byref(data),C.sizeof(data),None))
    return data.active


@contextmanager
def group(folder):
    key = hashlib.sha256(os.path.normcase(str(folder.resolve())).encode()).hexdigest()
    handle = checked(create(None, "Local\\LocalTranscribeGPU-"+key))
    try:
        yield handle
    finally:
        close(handle)


def require_idle(folder):
    with group(folder) as job:
        if active(job):
            raise Problem("GPU_CLEANUP_PENDING","이전 GPU 작업자와 자식의 종료 확인 후 다시 시도하세요.",3)


def stop(job):
    if active(job):
        checked(terminate(job, 73))
    deadline = time.monotonic()+5
    while active(job):
        if time.monotonic() >= deadline:
            raise Problem("GPU_CLEANUP_PENDING","GPU 작업자 종료 확인 대기 중입니다.",3)
        time.sleep(0.05)


def supervise(folder, command, env, log, *, stdout=None, timeout=None):
    # The outer CLI's kill-on-close job already owns all descendants, including
    # when the controller crashes before assignment. Native worker waits on stdin.
    from execution import contain_process_tree
    contain_process_tree()
    with locked(folder/".compute-lease",wait=False) as free, group(folder) as job:
        if not free or active(job):
            raise Problem("GPU_CLEANUP_PENDING","이전 GPU 실행이 종료되지 않았습니다.",3)
        check_cancel()
        proc = subprocess.Popen(command,env=env,stdin=subprocess.PIPE,stdout=stdout if stdout is not None else log,stderr=log)
        joined = False
        try:
            checked(assign(job,int(proc._handle)))
            joined = True
            proc.stdin.write(b"G")
            proc.stdin.close()
            deadline = time.monotonic()+timeout if timeout is not None else None
            exit_seen = None
            while True:
                check_cancel()
                if deadline is not None and time.monotonic() >= deadline:
                    raise Problem("GPU_DIAGNOSTIC_TIMEOUT","정밀 진단 제한 시간을 초과했습니다.",3)
                signaled = wait_handle(int(proc._handle),100)
                if signaled == 0:
                    return proc.wait(timeout=2)
                if signaled != 258:
                    raise C.WinError(C.get_last_error())
                code = W.DWORD()
                checked(get_exit(int(proc._handle),C.byref(code)))
                if code.value != 259:
                    if exit_seen is None:
                        exit_seen = time.monotonic()
                    if time.monotonic()-exit_seen >= 2:
                        raise Problem("GPU_WORKER_EXIT_STALLED","종료 신호가 지연되어 해당 작업자 그룹을 종료했습니다.",3,
                                      native_exit_code=code.value)
        finally:
            if joined:
                stop(job)
            else:
                proc.kill()
            if not proc.stdin.closed:
                proc.stdin.close()
            proc.wait(timeout=5)
