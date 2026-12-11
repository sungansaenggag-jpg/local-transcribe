"""Apply and read back a Windows job commit limit to the complete CLI process tree."""
import ctypes as C
import argparse
from ctypes import wintypes as W
import json
from pathlib import Path
import subprocess
import sys
import time

from runtime import APP, DEFAULTS
from verify_stage1 import DATA

class Basic(C.Structure):
    _fields_ = [("user", C.c_int64), ("job", C.c_int64), ("flags", W.DWORD),
                ("min_ws", C.c_size_t), ("max_ws", C.c_size_t), ("active", W.DWORD),
                ("affinity", C.c_size_t), ("priority", W.DWORD), ("schedule", W.DWORD)]

class Limit(C.Structure):
    _fields_ = [("basic", Basic), ("io", C.c_uint64*6), ("process_limit", C.c_size_t),
                ("job_limit", C.c_size_t), ("process_peak", C.c_size_t), ("job_peak", C.c_size_t)]


def attach(limit_bytes):
    api = C.WinDLL("kernel32", use_last_error=True)
    api.CreateJobObjectW.restype = W.HANDLE
    handle = W.HANDLE(api.CreateJobObjectW(None, None))
    limits = Limit()
    limits.basic.flags = 0x200
    limits.job_limit = limit_bytes
    if not (handle and api.SetInformationJobObject(handle, 9, C.byref(limits), C.sizeof(limits))
            and api.AssignProcessToJobObject(handle, W.HANDLE(-1))):
        raise C.WinError(C.get_last_error())
    def read():
        report = Limit()
        if not api.QueryInformationJobObject(handle, 9, C.byref(report), C.sizeof(report), None):
            raise C.WinError(C.get_last_error())
        assert report.basic.flags & 0x200 and report.job_limit == limit_bytes
        return report.job_peak
    read()
    return read


def main():
    if sys.argv[1:] == ["--control"]:
        peak = attach(128 * 2**20)
        probe = subprocess.run([sys.executable, "-c",
                                "from execution import contain_process_tree\ncontain_process_tree()\n"
                                "try: x=bytearray(160*2**20)\nexcept MemoryError: print('denied')"],
                               capture_output=True)
        assert probe.returncode == 0 and probe.stdout.strip() == b"denied", probe
        print("child allocation denied", peak())
        return
    parser = argparse.ArgumentParser()
    parser.add_argument("model", choices=["turbo","large-v3"])
    parser.add_argument("align", choices=["word","off"])
    parser.add_argument("speakers", choices=["auto","off"])
    parser.add_argument("name")
    parser.add_argument("--audio", type=Path, default=DATA/"02-한국어-두화자.wav")
    parser.add_argument("--explicit", action="store_true")
    args = parser.parse_args()
    audio = args.audio.resolve()
    limit = 5 * 2**30
    peak = attach(limit)
    req = dict(input=str(audio), settings=dict(model=args.model, align=args.align, speakers=args.speakers))
    if args.explicit:
        req["settings"] = DEFAULTS | req["settings"]
    start = time.monotonic()
    p = subprocess.run([sys.executable, str(APP/"cli.py"), "transcribe", "-"],
                       input=json.dumps(req).encode(), capture_output=True)
    s = json.loads(p.stdout)
    row = dict(input=audio.name, limit=limit, job_peak_commit=peak(), job_id=s["job_id"], status=s["status"],
               settings=req["settings"], elapsed=round(time.monotonic()-start,2), optional=s.get("optional_stages"),
               error=s.get("error"), files=list(s["files"]), effective=s.get("effective_settings"))
    if s["files"].get("json"):
        r = json.loads(Path(s["files"]["json"]).read_bytes())
        row.update(asr_peak_ws=r["worker_peak_bytes"], duration=r["duration_ms"], segments=len(r["segments"]))
    (APP/"checks/endurance"/("budget-"+args.name+".json")).write_text(json.dumps(row,indent=2), "utf-8")
    print(json.dumps(row, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
