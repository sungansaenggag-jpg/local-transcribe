import hashlib
from itertools import groupby
import json
import os
from pathlib import Path
import re
import tempfile
import time
from job_artifacts import job_entry, verified

from runtime import Problem


def checksum(path):
    with Path(path).open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def publish(path, content, *, replace=False):
    """Windows rename without replace protects completed revisions and external edits."""
    job_entry(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        with temp.open("wb") as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        if replace:
            # Windows readers (status polling, antivirus) may briefly deny a rename.
            for attempt in range(20):
                try:
                    temp.replace(path)
                    break
                except PermissionError as exc:
                    if getattr(exc,"winerror",None) not in (5,32,33) or attempt==19:
                        raise
                    time.sleep(.025)
        else:
            try:
                temp.rename(path)
            except FileExistsError:
                if path.read_bytes() != content:
                    raise Problem("REVISION_CONFLICT", "기존 파일이 달라 덮어쓸 수 없습니다.", 5,
                                  file=str(path))
    finally:
        temp.unlink(missing_ok=True)


def timestamp(ms, sep):
    seconds, fraction = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}{sep}{fraction:03}"


def speaker_rows(segment):
    """Split a sentence at supported speaker changes using slices of its original text."""
    units = segment.get("units", [])
    if "speaker" not in segment or not units:
        return [segment]
    labels = {u.get("speaker") for u in units}
    if len(labels) == 1:
        return [segment | {"speaker": units[0].get("speaker")}]
    if any(u["start_ms"] is None or u["end_ms"] is None for u in units):
        return [segment | {"speaker": "여러 화자" if len(labels - {None}) > 1 else None}]
    rows = []
    for label, group in groupby(units, key=lambda u: u.get("speaker")):
        words = list(group)
        start, end = words[0]["start_ms"], words[-1]["end_ms"]
        if start >= end or (rows and start < rows[-1]["end_ms"]):
            return [segment | {"speaker": "여러 화자" if len(labels - {None}) > 1 else None}]
        text = segment["text"][words[0]["char_start"]:words[-1]["char_end"]]
        rows.append(dict(text=text, start_ms=start, end_ms=end, speaker=label))
    return rows


def render(segments, fmt, offset_ms=0):
    parts = []
    rows = (row for source in segments for row in speaker_rows(source))
    for idx, segment in enumerate(rows, 1):
        if offset_ms:
            segment = segment | {k:segment[k]+offset_ms for k in ("start_ms","end_ms")}
        text = segment["text"]
        label = ("[" + (segment["speaker"] or "화자 미상") + "] ") if "speaker" in segment else ""
        times = f"{timestamp(segment['start_ms'], '.')} – {timestamp(segment['end_ms'], '.')}"
        if fmt == "txt":
            prefix = f"[{times}] " if label or "units" in segment else ""
            parts.append(prefix + label + text)
        elif fmt == "md":
            escaped = re.sub(r"([\\`*_{}\[\]()#+.!|>~\-])", r"\\\1",
                             text.replace("&", "&amp;").replace("<", "&lt;"))
            parts.append(f"**{times}**  \n{label}{escaped}")
        elif fmt == "srt":
            parts.append(f"{idx}\n{timestamp(segment['start_ms'], ',')} --> "
                         f"{timestamp(segment['end_ms'], ',')}\n{label}{text}")
        else:
            raise ValueError(fmt)
    delimiter = "\n" if fmt == "txt" else "\n\n"
    return (delimiter.join(parts) + "\n").encode("utf-8")


def verify_exports(files, result):
    """Legacy manifests authenticate exports via the immutable JSON and its renderer."""
    for fmt, path in files.items():
        if fmt != "json":
            offset = result.get("media_offset_ms", 0) if fmt == "srt" else 0
            expected = render(result["segments"], fmt, offset)
            verified(path, hashlib.sha256(expected).hexdigest())


def export_revision(folder, result, formats):
    if "srt" in formats and result.get("media_offset_ms",0) is None:
        raise Problem("INVALID_INPUT","검증된 영상 시각 대응이 없어 SRT를 만들 수 없습니다.")
    if not result["segments"]:
        return {}
    files = {}
    for fmt in formats:
        path = folder / f"{result['revision_id']}.{fmt}"
        offset = result.get("media_offset_ms",0) if fmt=="srt" else 0
        publish(path, render(result["segments"], fmt, offset))
        files[fmt] = str(path)
    return files
