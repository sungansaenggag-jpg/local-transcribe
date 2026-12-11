"""Exercise cancellation, owner death, and actual recovery in disposable jobs."""
import json
import os
import signal
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4
from unittest.mock import patch
import ctypes
from ctypes import wintypes as wt

import cli
import jobs
from execution import check_cancel
from outputs import checksum
from runtime import APP,RUNS
from verify_stage1 import DATA,invoke


def processes():
    class Entry(ctypes.Structure):
        _fields_=[("size",wt.DWORD),("usage",wt.DWORD),("pid",wt.DWORD),("heap",ctypes.c_size_t),
                  ("module",wt.DWORD),("threads",wt.DWORD),("parent",wt.DWORD),("priority",wt.LONG),
                  ("flags",wt.DWORD),("exe",wt.WCHAR*260)]
    api=ctypes.windll.kernel32
    api.CreateToolhelp32Snapshot.restype=wt.HANDLE
    handle=wt.HANDLE(api.CreateToolhelp32Snapshot(2,0))
    row=Entry()
    row.size=ctypes.sizeof(row)
    found={}
    try:
        ok=api.Process32FirstW(handle,ctypes.byref(row))
        while ok:
            found[row.pid]=row.parent
            ok=api.Process32NextW(handle,ctypes.byref(row))
    finally:
        api.CloseHandle(handle)
    return found


def barrier(action):
    def guarded(*args,**kwargs):
        path=Path(sys.argv_marker)
        path.touch()
        deadline=time.monotonic()+90
        while not path.with_suffix(".continue").exists():
            check_cancel()
            if time.monotonic()>deadline:
                raise TimeoutError("verification driver did not release the barrier")
            time.sleep(.05)
        return action(*args,**kwargs)
    return guarded


def child(stage, marker):
    target = "decode" if stage=="decode" else "export_revision"
    sys.argv_marker=marker
    sys.argv=["cli.py","transcribe","-"]
    with patch.object(jobs,target,barrier(getattr(jobs,target))):
        return cli.main()


def verify(stage, crash=False):
    job=str(uuid4())
    marker=APP/"checks"/job
    path=DATA/"05-en_us.wav"
    args=dict(job_id=job,input=str(path),settings=dict(language="en",align="word"))
    cmd=[sys.executable,str(APP/"cli.py"),"transcribe","-"]
    if stage in ("decode","export"):
        cmd=[sys.executable,__file__,"--child",stage,str(marker)]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as process:
        process.stdin.write(json.dumps(args).encode())
        process.stdin.close()
        until=time.monotonic()+420
        children=[]
        while time.monotonic()<until:
            manifest=RUNS/job/"job.json"
            if manifest.exists():
                state=jobs.read_json(manifest)
                tree=processes()
                children=[pid for pid,parent in tree.items() if parent==state["owner_pid"]]
                children += [pid for pid,parent in tree.items() if parent in children]
                if state["stage"]==stage and (marker.exists() if stage in ("decode","export") else children):
                    break
            assert process.poll() is None,process.stdout.read()
            time.sleep(.05)
        else:
            marker.with_suffix(".continue").touch()
            raise AssertionError(stage)
        if stage in ("transcribe","align"):
            time.sleep(1)
        if crash:
            assert state["owner_pid"]==process.pid or tree[state["owner_pid"]]==process.pid
            os.kill(state["owner_pid"],signal.SIGTERM)
        else:
            response=invoke("cancel",dict(job_id=job,attempt_id=state["attempt_id"]))
            assert response["cancel_requested"]
        process.wait(15)
    status=invoke("status",dict(job_id=job))
    assert status["status"]==("interrupted" if crash else "cancelled"),status
    for _ in range(100):
        if not set(children).intersection(processes()):
            break
        time.sleep(.1)
    assert not set(children).intersection(processes())
    saved={k:(v["revision_id"],v["sha256"]) for k,v in status.get("checkpoints",{}).items()}
    assert invoke("resume",dict(job_id=job,input=str(DATA/"05-ja_jp.wav")),5)["error"]["code"]=="REQUEST_CONFLICT"
    done=invoke("resume",dict(job_id=job))
    assert done["status"]=="completed" and done["attempt_id"]!=state["attempt_id"]
    for k,(rev,digest) in saved.items():
        v=done["checkpoints"][k]
        assert v["revision_id"]==rev and checksum(v["json"])==digest
    assert invoke("cancel",dict(job_id=job,attempt_id=state["attempt_id"]),5)["error"]["code"]=="REQUEST_CONFLICT"
    print("PASS",stage,"crash" if crash else "cancel",job,"reused",list(saved),"children",len(children),flush=True)

if __name__=="__main__":
    if sys.argv[1:2]==["--child"]:
        sys.exit(child(*sys.argv[2:]))
    for stage in ("decode","transcribe","align","export"):
        verify(stage,crash=stage=="align")
