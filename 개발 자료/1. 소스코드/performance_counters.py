"""Read global Windows memory counters for context during endurance trials."""
import ctypes as C
from ctypes import wintypes as W
import csv
from pathlib import Path
import sys
import time


class Value(C.Structure):
    _fields_ = [("status", W.DWORD), ("number", C.c_double)]


class Counters:
    def __init__(self):
        self.api = C.WinDLL("pdh")
        self.query = W.HANDLE()
        self.handles = {}
        self.values = {}
        if self.api.PdhOpenQueryW(None, 0, C.byref(self.query)):
            return
        for name, path in {
            "available_mib": r"\Memory\Available MBytes",
            "commit_bytes": r"\Memory\Committed Bytes",
            "pages_input_per_s": r"\Memory\Pages Input/sec",
            "pagefile_usage_pct": r"\Paging File(_Total)\% Usage",
        }.items():
            handle = W.HANDLE()
            if not self.api.PdhAddEnglishCounterW(self.query, path, 0, C.byref(handle)):
                self.handles[name] = handle
        self.api.PdhCollectQueryData(self.query)

    def sample(self):
        if not self.query or self.api.PdhCollectQueryData(self.query):
            return
        for name, handle in self.handles.items():
            result = Value()
            if self.api.PdhGetFormattedCounterValue(handle, 0x200, None, C.byref(result)) or result.status not in (0,1):
                continue
            data = self.values.setdefault(name, [0, result.number, result.number, 0])
            data[0] += 1
            data[1] = min(data[1], result.number)
            data[2] = max(data[2], result.number)
            data[3] += result.number

    def finish(self):
        if self.query:
            self.api.PdhCloseQuery(self.query)
        return {name:dict(samples=n,minimum=round(low,3),maximum=round(high,3),mean=round(total/n,3))
                for name,(n,low,high,total) in self.values.items()}


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    counters = Counters()
    deadline = time.monotonic() + 4*3600
    stop = directory/"stop-observer"
    previous = stop.stat().st_mtime_ns if stop.exists() else None
    with (directory/"host-memory.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["unix_s", *counters.handles])
        while time.monotonic() < deadline:
            if stop.exists() and stop.stat().st_mtime_ns != previous:
                break
            time.sleep(5)
            counters.values.clear()
            counters.sample()
            writer.writerow([round(time.time(),2), *(counters.values[k][3] if k in counters.values else ""
                                                   for k in counters.handles)])
            stream.flush()
    counters.finish()
