"""Recover after a simulated full disk and a genuine Windows exclusive file lock."""
import ctypes as C
from ctypes import wintypes as W
import errno
import json
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch
from uuid import uuid4

import cli
from outputs import checksum
from runtime import APP
from verify_stage1 import DATA,invoke


def child():
    sys.argv=["cli.py","transcribe","-"]
    with patch("jobs.export_revision",side_effect=OSError(errno.ENOSPC,"저장 공간 부족 시험")):
        return cli.main()


def main():
    folder=APP/"checks"/str(uuid4())
    folder.mkdir(parents=True)
    path=folder/"원음.wav"
    shutil.copyfile(DATA/"05-en_us.wav",path)
    cmd=[sys.executable,__file__,"--child"]
    p=subprocess.run(cmd,input=json.dumps(dict(input=str(path),settings=dict(language="en"))).encode(),capture_output=True)
    s=json.loads(p.stdout)
    assert p.returncode==3 and s["status"]=="partial" and s["error"]["code"]=="ARTIFACT_WRITE_FAILED"
    job=s["job_id"]; rev=s["revision_id"]
    digest=checksum(s["files"]["json"])
    dest=folder/"옮긴 원음.wav"
    path.rename(dest)
    done=invoke("resume",dict(job_id=job,input=str(dest)))
    assert done["status"]=="completed" and done["revision_id"]==rev and done["source"]["path"]==str(dest)
    assert checksum(done["files"]["json"])==digest
    output=Path(done["files"]["srt"])
    expected=checksum(output)
    kernel=C.windll.kernel32
    kernel.CreateFileW.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,C.c_void_p,W.DWORD,W.DWORD,W.HANDLE]
    kernel.CreateFileW.restype=W.HANDLE
    lock=kernel.CreateFileW(str(output),0x80000000,0,None,3,0,None)
    assert lock!=W.HANDLE(-1).value
    try:
        p=subprocess.run([sys.executable,str(APP/"cli.py"),"export","-"],
                         input=json.dumps(dict(job_id=job,revision_id=rev,formats=["srt"])).encode(),capture_output=True)
        assert p.returncode!=0 and json.loads(p.stdout)["error"]
        assert invoke("view",dict(job_id=job))["result"]["revision_id"]==rev
    finally:
        kernel.CloseHandle(W.HANDLE(lock))
    assert checksum(output)==expected and checksum(done["files"]["json"])==digest
    assert invoke("export",dict(job_id=job,revision_id=rev))["revision_id"]==rev
    print("PASS disk-full injection, moved source, exclusive lock and reopen",job,rev,flush=True)


if __name__=="__main__":
    if sys.argv[1:]==["--child"]: sys.exit(child())
    main()
