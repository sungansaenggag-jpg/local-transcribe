"""Sample the current working set and private commit of live descendants of a test job."""
import csv
import ctypes as C
from ctypes import wintypes as W
from pathlib import Path
import time
import sys

from jobs import read_json
from verify_recovery import processes
from worker import MemoryCounters

class Memory(MemoryCounters):
    _fields_ = [("PrivateUsage", C.c_size_t)]


def sample(tree, owner):
    family = {owner}
    while True:
        new = {pid for pid,parent in tree.items() if parent in family}
        if new <= family:
            break
        family.update(new)
    usage = []
    kernel = C.windll.kernel32
    kernel.OpenProcess.restype = W.HANDLE
    for pid in family:
        handle = W.HANDLE(kernel.OpenProcess(0x410,False,pid))
        if not handle:
            continue
        try:
            mem = Memory()
            mem.cb = C.sizeof(mem)
            if C.windll.psapi.GetProcessMemoryInfo(handle,C.byref(mem),mem.cb):
                usage.append((mem.WorkingSetSize,mem.PrivateUsage))
        finally:
            kernel.CloseHandle(handle)
    return usage


def main():
    out = Path(sys.argv[1])
    roots = [Path(arg) for arg in sys.argv[2:]]
    started = time.time()-3600
    with (out/"process-memory.csv").open("w",newline="",encoding="utf-8") as fp:
        writer=csv.writer(fp)
        writer.writerow(["unix_s","job","stage","process_count","working_set_sum","private_commit_sum","largest_working_set"])
        deadline=time.monotonic()+3*3600
        while time.monotonic()<deadline and not (out/"stop-observer").exists():
            tree = processes()
            for root in roots:
                paths=sorted((p for p in root.glob("*/job.json") if p.stat().st_mtime>=started),
                             key=lambda p:p.stat().st_mtime,reverse=True)
                for path in paths[:8]:
                    state=read_json(path)
                    if state["status"]!="running" or state["owner_pid"] not in tree:
                        continue
                    usage=sample(tree,state["owner_pid"])
                    if usage:
                        writer.writerow([round(time.time(),2),state["job_id"],state["stage"],len(usage),
                                         sum(w for w,_ in usage),sum(c for _,c in usage),max(w for w,_ in usage)])
            fp.flush()
            time.sleep(5)


if __name__=="__main__":
    main()
