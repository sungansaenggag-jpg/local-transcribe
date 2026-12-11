"""Isolated CPU ASR worker. Only the parent CLI publishes job artifacts."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sys
import time
import wave

from compute_worker import bind, ct_info
from locking import locked
from runtime import BASE, FOLDERS, MODELS, RUNS, ffbin, resolve


class MemoryCounters(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
        (name, ctypes.c_size_t) for name in ("PeakWorkingSetSize", "WorkingSetSize",
         "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
         "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]


def peak_memory():
    counters = MemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    handle = wintypes.HANDLE(-1)  # pseudo-handle for this process
    if not ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
        raise ctypes.WinError()
    return counters.PeakWorkingSetSize


def read_samples(audio):
    import numpy as np
    with wave.open(str(audio), "rb") as reader:
        data = reader.readframes(reader.getnframes())
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768


def transcribe(samples, settings):
    target = bind(settings)
    import torch
    import whisperx
    from whisperx.vads.pyannote import Pyannote

    class RecordingVad(Pyannote):
        def merge_chunks(self, segments, chunk_size, onset, offset):
            self.groups = super().merge_chunks(segments, chunk_size, onset, offset)
            return self.groups

    torch.set_num_threads(settings["threads"])
    detector = RecordingVad(torch.device("cpu"), vad_onset=settings["vad_onset"])
    model = whisperx.load_model(
        "./" + FOLDERS[settings["model"]], language=settings["language"], **target, local_files_only=True, threads=settings["threads"],
        vad_model=detector, asr_options={"beam_size": settings["beam_size"]},
        vad_options={k: settings[k] for k in ("chunk_size", "vad_onset", "vad_offset")})
    execution = ct_info(model.model.model, settings)
    result = model.transcribe(samples, language=settings["language"], task="transcribe",
                              batch_size=settings["batch_size"], chunk_size=settings["chunk_size"])
    if result["language"] != settings["language"]:
        raise ValueError("실행 언어가 요청과 다릅니다.")
    duration = round(len(samples) / 16)
    def span(start, end):
        return dict(start_ms=max(0, round(1000*start)), end_ms=min(duration, round(1000*end)))
    groups = [span(g["start"], g["end"]) | {"speech": [span(a,b) for a,b in g["segments"]]}
              for g in detector.groups]
    segments = []
    for idx, entry in enumerate(result["segments"]):
        start = round(entry["start"] * 1000)
        end = round(entry["end"] * 1000)
        # VAD boundaries are frame-based. Limit the last frame to the decoded signal.
        end = min(end, duration)
        if not 0 <= start < end or (segments and start < segments[-1]["start_ms"]):
            raise ValueError("전사 시간이 작업 음성 범위를 벗어났습니다.")
        segments.append(dict(id=f"s{idx+1}", text=entry["text"].strip(), start_ms=start,
                             end_ms=end, time_source="asr_segment"))
    return dict(stage_execution={"transcribe":execution}, segments=segments, vad_evidence={"source": "whisperx_pyannote_merge", "groups": groups},
                duration_ms=duration, applied_language=result["language"],
                requested_language=settings["language"], detected_language=None, alignment_language=None)


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise RuntimeError("선택 단계는 로컬 부품만 사용할 수 있습니다.")


def main():
    started = time.perf_counter()
    audio, output = (Path(arg).resolve() for arg in sys.argv[1:3])
    settings = resolve(json.loads(sys.argv[3]))
    cache = BASE / "데이터"
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                      PYANNOTE_METRICS_ENABLED="0", TORCH_HOME=str(cache / "torch-home"),
                      NLTK_DATA=str(cache / "nltk_data"), MPLBACKEND="Agg")
    os.environ["PATH"] = str(ffbin()) + os.pathsep + os.environ["PATH"]
    RUNS.mkdir(exist_ok=True)
    with locked(RUNS / ".inference"), os.add_dll_directory(str(ffbin())):
        os.chdir(MODELS)
        samples = read_samples(audio)
        if len(sys.argv) == 4:
            result = transcribe(samples, settings)
        elif sys.argv[4] == "retry":
            sys.addaudithook(offline)
            from retry_asr import retry_audio
            result = retry_audio(samples, json.loads(Path(sys.argv[5]).read_bytes()), settings)
        else:
            sys.addaudithook(offline)
            from alignment_stage import align_audio
            from speaker_stage import diarize_audio
            process = {"align": align_audio, "speakers": diarize_audio}[sys.argv[4]]
            gpu = None
            if settings.get(sys.argv[4]+"_device", "cpu") == "amd-rocm":
                from amd_stages import bind as bind_stages
                gpu = bind_stages()
            elif settings.get(sys.argv[4]+"_device") == "nvidia-cuda":
                from cuda_runtime import bind_stage
                gpu = bind_stage()
            result = process(samples, json.loads(Path(sys.argv[5]).read_bytes()), settings, gpu)
    result["worker_seconds"] = round(time.perf_counter() - started, 3)
    result["worker_peak_bytes"] = peak_memory()
    output.write_text(json.dumps(result, ensure_ascii=False), "utf-8")


if __name__ == "__main__":
    if os.getenv("LT_GPU_GATE") == "1":
        if sys.stdin.buffer.read(1) != b"G":
            sys.exit(3)
        try:
            sys.addaudithook(offline)
            main()
        except Exception as exc:
            from compute_worker import gpu_error
            Path(sys.argv[2]+".error").write_text(json.dumps(gpu_error(exc, optional=os.getenv("LT_OPTIONAL_STAGE") == "1")), "utf-8")
            if os.getenv("LT_OPTIONAL_STAGE") == "1":
                import traceback
                traceback.print_exc()
                sys.stderr.flush()
                os._exit(3)
            raise
        if os.getenv("LT_OPTIONAL_STAGE") == "1":
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(0)
    else:
        main()
