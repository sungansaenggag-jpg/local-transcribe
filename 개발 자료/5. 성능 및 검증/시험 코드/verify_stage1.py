"""Repeat the stage-one acceptance run with the existing, public benchmark fixtures."""
import json
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

from runtime import APP, BASE, ffbin
from score import normalized, score

DATA = BASE / "시험 음성"


def invoke(command, request, expected=0):
    proc = subprocess.run([sys.executable, str(APP / "cli.py"), command, "-"],
                          input=json.dumps(request).encode(), capture_output=True)
    response = json.loads(proc.stdout.decode("utf-8"))
    assert proc.returncode == expected, (command, response, proc.stderr.decode(errors="replace"))
    assert response["api_version"] == "1"
    return response


def trial(path, model, reference):
    request = dict(input=str(path), settings={"model": model}, job_id=str(uuid4()))
    started = time.perf_counter()
    state = invoke("transcribe", request)
    elapsed = round(time.perf_counter() - started, 3)
    result = json.loads(Path(state["files"]["json"]).read_bytes())
    assert state["status"] == "completed" and state["job_id"] == request["job_id"]
    assert result["settings"]["model"] == model and result["applied_language"] == "ko"
    assert result["detected_language"] is None and result["alignment_language"] is None
    segments = result["segments"]
    assert segments and all(0 <= s["start_ms"] < s["end_ms"] <= result["duration_ms"] for s in segments)
    texts = [s["text"] for s in segments]
    txt = Path(state["files"]["txt"]).read_text("utf-8").splitlines()
    srt = Path(state["files"]["srt"]).read_text("utf-8").strip().split("\n\n")
    assert txt == texts == [cue.split("\n", 2)[2] for cue in srt]
    md = Path(state["files"]["md"]).read_text("utf-8").strip().split("\n\n")
    assert [normalized(p.split("\n", 1)[1]) for p in md] == [normalized(t) for t in texts]
    actual = " ".join(texts)
    metrics = dict(input=path.name, sha256=state["input_sha256"], model=model, job_id=state["job_id"],
                   revision_id=state["revision_id"], duration_ms=result["duration_ms"],
                   wall_seconds=elapsed, worker_seconds=result["worker_seconds"],
                   worker_peak_mib=round(result["worker_peak_bytes"]/2**20, 2),
                   **score(reference, actual))
    return state, metrics, actual


def main():
    out = APP / "checks" / str(uuid4())
    out.mkdir(parents=True)
    quality = json.loads((DATA / "추가 한국어 기준.json").read_bytes())
    audio = DATA / quality["audio"]
    records = []

    def record(metrics):
        records.append(metrics)
        (out / "measurements.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), "utf-8")
        print(metrics["input"], metrics["model"], metrics["wall_seconds"], metrics["errors"], flush=True)

    for cycle, order in enumerate([("turbo", "large-v3"), ("large-v3", "turbo"),
                                   ("turbo", "large-v3"), ("large-v3", "turbo")]):
        for model in order:
            state, metrics, actual = trial(audio, model, quality["reference"])
            metrics["cycle"] = cycle
            metrics["missing_reference_terms"] = [term for item in quality["items"] for term in item["terms"]
                                                  if normalized(term) not in normalized(actual)]
            record(metrics)

    repeat = DATA / "03-한국어-모델비교.wav"
    ref = repeat.with_suffix(".txt").read_text("utf-8-sig")
    for model in ("turbo", "large-v3"):
        _, metrics, actual = trial(repeat, model, ref)
        record(metrics)

    names = []
    for suffix, codec in (("mp3", "libmp3lame"), ("m4a", "aac")):
        folder = out / ("한글 경로 " + suffix)
        folder.mkdir()
        dest = folder / ("같은 파일." + suffix)
        subprocess.run([ffbin() / "ffmpeg.exe", "-v", "error", "-i", audio, "-c:a", codec, dest],
                       check=True)
        state, metrics, _ = trial(dest, "turbo", quality["reference"])
        record(metrics)
        names.append(state["job_id"])
    assert len(set(names)) == 2
    print("Evidence:", out, flush=True)


if __name__ == "__main__":
    main()
