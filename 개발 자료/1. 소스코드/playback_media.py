"""Verify the job's selected audio and reduce PCM into a bounded peak envelope."""
from array import array
from dataclasses import dataclass
import hashlib
from pathlib import Path
import wave


def signature(path):
    info = path.stat()
    return info.st_size, info.st_mtime_ns, info.st_ino


def checked(cancel):
    if cancel.is_set():
        raise InterruptedError("다른 작업을 열었습니다.")


def verify_hash(path, expected, cancel):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(131072):
            checked(cancel)
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError(f"파일 내용이 작업 기록과 다릅니다 · {path.name}")


@dataclass(frozen=True)
class Media:
    source: Path
    pcm: Path
    signatures: tuple
    frames: int
    peaks: tuple

    def verify_identity(self):
        if self.signatures != (signature(self.source), signature(self.pcm)):
            raise ValueError("음원 파일이 바뀌었습니다. 작업을 다시 여세요.")


def inspect_media(state, result, cancel):
    decoded = state["decoded"]
    source, pcm = Path(state["source"]["path"]), Path(decoded["path"])
    binding = dict(input_sha256=state["input_sha256"], track=state["source"]["track"],
                   ffmpeg=state["environment"]["versions"]["ffmpeg"])
    if (decoded["binding"] != binding or result["track"] != binding["track"]
            or result["input_sha256"] != binding["input_sha256"]):
        raise ValueError("전사 결과와 음원의 트랙 또는 원본 기록이 다릅니다.")
    signatures = signature(source), signature(pcm)
    verify_hash(source, binding["input_sha256"], cancel)
    verify_hash(pcm, decoded["sha256"], cancel)
    peaks = []
    with wave.open(str(pcm), "rb") as reader:
        frames = reader.getnframes()
        if ((reader.getnchannels(), reader.getsampwidth(), reader.getframerate(), reader.getcomptype())
                != (1, 2, 16000, "NONE") or frames <= 0
                or round(frames / 16) != decoded["duration_ms"] or decoded["duration_ms"] != result["duration_ms"]):
            raise ValueError("작업 기록과 PCM의 형식 또는 길이가 다릅니다.")
        bins = min(frames, 2048)
        for index in range(bins):
            # On long tracks let Tk finish batches of window messages between reductions.
            if frames > 16000 * 60 and index % 4 == 0 and cancel.wait(.002):
                raise InterruptedError("다른 작업을 열었습니다.")
            left = index * frames // bins
            remaining = (index + 1) * frames // bins - left
            low, high = 32767, -32768
            while remaining:
                checked(cancel)
                count = min(remaining, 16384)
                samples = array("h", reader.readframes(count))
                if len(samples) != count:
                    raise ValueError("음원 데이터가 중간에서 끊겼습니다.")
                low, high = min(low, min(samples)), max(high, max(samples))
                remaining -= count
            peaks.append((low, high))
    media = Media(source, pcm, signatures, frames, tuple(peaks))
    media.verify_identity()
    return media
