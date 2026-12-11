"""Verified model timings on identical, repeatable Korean recordings."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4
import wave

from outputs import checksum
from runtime import APP
from verify_stage1 import DATA
from score import normalized
from performance_counters import Counters

OUT = APP / "checks" / "endurance"
SOURCES = ["01-한국어-시간기준.wav", "06-한국어-숫자와고유명사.wav", "03-한국어-모델비교.wav"]


def fixture(minutes):
    blocks = []
    refs = []
    for name in SOURCES:
        with wave.open(str(DATA / name), "rb") as src:
            assert (src.getframerate(), src.getnchannels(), src.getsampwidth()) == (16000, 1, 2)
            blocks.append(src.readframes(src.getnframes()))
        ref = (json.loads((DATA / "추가 한국어 기준.json").read_bytes())["reference"]
               if name.startswith("06") else (DATA / name).with_suffix(".txt").read_text("utf-8-sig"))
        refs.append(ref)
    unit = b"".join(blocks)
    assert len(unit) <= 120 * 32000 and minutes % 2 == 0
    unit += bytes(120 * 32000 - len(unit))
    path = OUT / f"ko-{minutes}m.wav"
    with wave.open(str(path), "wb") as dest:
        dest.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        for _ in range(minutes // 2):
            dest.writeframesraw(unit)
    return path, normalized(" ".join(refs) * (minutes // 2))


def edit_distance(reference, actual):
    """Myers bit-vector Levenshtein distance with one bit per reference character."""
    if not reference:
        return len(actual)
    masks = {}
    for i, char in enumerate(reference):
        masks[char] = masks.get(char, 0) | (1 << i)
    high = 1 << (len(reference) - 1)
    pos, neg, distance = -1, 0, len(reference)
    for char in actual:
        eq = masks.get(char, 0)
        vertical = eq | neg
        horizontal = (((eq & pos) + pos) ^ pos) | eq
        hp = neg | ~(horizontal | pos)
        hn = pos & horizontal
        distance += bool(high & hp) - bool(high & hn)
        hp = (hp << 1) | 1
        hn <<= 1
        pos = hn | ~(vertical | hp)
        neg = hp & vertical
    return distance


def measure(minutes, model, align, speakers, tag):
    OUT.mkdir(parents=True, exist_ok=True)
    audio, reference = fixture(minutes)
    job = str(uuid4())
    req = dict(job_id=job, input=str(audio), settings=dict(model=model, align=align, speakers=speakers))
    print(tag, job, flush=True)
    start = time.monotonic()
    counters = Counters()
    folder = APP / "runs" / job
    peak_disk = 0
    with subprocess.Popen([sys.executable, str(APP/"cli.py"), "transcribe", "-"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        payload = json.dumps(req).encode()
        while True:
            try:
                output, err = proc.communicate(payload, timeout=2)
                break
            except subprocess.TimeoutExpired:
                payload = None
                counters.sample()
                total = 0
                for f in folder.rglob("*"):
                    try:
                        if f.is_file():
                            total += f.stat().st_size
                    except FileNotFoundError:
                        pass
                peak_disk = max(peak_disk, total)
    state = json.loads(output)
    elapsed = round(time.monotonic() - start, 2)
    row = dict(job=job, minutes=minutes, settings=req["settings"], elapsed_s=elapsed, status=state["status"],
               error=state.get("error"), rtf=round(elapsed/(minutes*60), 4), input_sha256=checksum(audio),
               disk_sampled_peak_bytes=peak_disk, optional=state.get("optional_stages"),
               system_memory=counters.finish())
    if state.get("files", {}).get("json"):
        result = json.loads(Path(state["files"]["json"]).read_bytes())
        segs = result["segments"]
        assert result["duration_ms"] == minutes * 60000
        assert segs and all(0 <= s["start_ms"] < s["end_ms"] <= result["duration_ms"] for s in segs)
        text = normalized(" ".join(s["text"] for s in segs))
        row.update(peak_asr_bytes=result["worker_peak_bytes"], reference_chars=len(reference),
                   errors=edit_distance(reference, text), segments=len(segs),
                   first_ms=segs[0]["start_ms"], last_ms=segs[-1]["end_ms"],
                   files={k:Path(v).stat().st_size for k,v in state["files"].items() if Path(v).is_file()})
    row["retained_bytes"] = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
    (OUT / (tag + ".json")).write_text(json.dumps(row, ensure_ascii=False, indent=2), "utf-8")
    print(row, flush=True)
    assert proc.returncode == 0 and row["status"] == "completed", (state, err[-1000:])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("minutes", type=int)
    parser.add_argument("model", choices=["turbo", "large-v3"])
    parser.add_argument("align", choices=["off", "word"])
    parser.add_argument("speakers", choices=["off", "auto"])
    parser.add_argument("tag")
    args = parser.parse_args()
    measure(**vars(args))
