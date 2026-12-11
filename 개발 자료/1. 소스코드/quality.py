"""Read-only, evidence-based review. Intervals use half-open decoded-audio milliseconds."""
from bisect import bisect_right
from difflib import SequenceMatcher
import re

from jobs import existing, job_uuid
from job_artifacts import job_entry, verified_json
from locking import locked
from runtime import Problem, RUNS
from score import normalized

RULES = dict(version="1", speech_gap_ms=1000, long_ko_unit_ms=1500,
             minimum_audio_fraction=0.10, adjacent_similarity=0.90)


def job_folder(value):
    folder = RUNS / job_uuid(value)
    if not job_entry(folder).is_dir():
        raise Problem("INVALID_INPUT", "작업 번호를 확인하세요.")
    return folder


def revision(state, rev):
    if rev and rev == state.get("revision_id"):
        path, digest = state["files"]["json"], state["result_sha256"]
    else:
        item = next((c for c in state.get("checkpoints", {}).values() if c["revision_id"] == rev), None)
        if item is None:
            raise Problem("REVISION_CONFLICT", "작업에 등록된 결과판을 지정하세요.", 5)
        path, digest = item["json"], item["sha256"]
    return verified_json(path, digest, job_id=state["job_id"], revision_id=rev)


def union(rows):
    merged = []
    for a, b in sorted(rows):
        if a >= b:
            continue
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


class Coverage:
    def __init__(self, rows):
        self.rows = union(rows)
        self.ends = [b for _, b in self.rows]

    def gaps(self, a, b):
        i = bisect_right(self.ends, a)
        while i < len(self.rows) and self.rows[i][0] < b:
            start, end = self.rows[i]
            if a < start:
                yield a, start
            a = max(a, end)
            i += 1
        if a < b:
            yield a, b


def bounds(row):
    return row["start_ms"], row["end_ms"]


def review_result(data):
    segments = data["segments"]
    sources = {}
    if "vad_evidence" in data:
        sources["pyannote_vad"] = [bounds(v) for g in data["vad_evidence"]["groups"] for v in g["speech"]]
    if "speaker_turns" in data:
        sources["community1"] = [bounds(v) for v in data["speaker_turns"]]
    units = [u for s in segments for u in s.get("units", [])]
    timed = [u for u in units if u.get("start_ms") is not None and u.get("end_ms") is not None]
    coverage = Coverage([bounds(u) for u in timed] +
                        [bounds(s) for s in segments if s["text"].strip() and not s.get("units")])
    audio = Coverage(span for spans in sources.values() for span in spans)
    signals = []

    def mark(a, b, reason, detail, **evidence):
        signals.append(dict(start_ms=a, end_ms=b, reason=reason, detail=detail, **evidence))

    for name, spans in sources.items():
        for a, b in union(spans):
            for x, y in coverage.gaps(a, b):
                if y-x >= RULES["speech_gap_ms"]:
                    mark(x, y, "speech_gap", "speech_without_text_time", source=name)
    previous = ""
    for seg in segments:
        a,b = bounds(seg)
        if sources and b > a and seg["text"].strip():
            fraction = 1 - sum(y-x for x,y in audio.gaps(a,b))/(b-a)
            if fraction < RULES["minimum_audio_fraction"]:
                mark(a,b,"weak_audio_support","low_overlap", segment_id=seg["id"],
                     audio_fraction=round(fraction, 3), sources=list(sources))
        previous_end = None
        for unit in seg.get("units", []):
            x,y = bounds(unit)
            if unit.get("time_source") not in ("aligned", "asr_word_estimate") or x is None or y is None:
                mark(a if x is None else x, b if y is None else y,"unusual_timing","uncertain_unit",
                     segment_id=seg["id"], text=unit["text"])
            elif y <= x or (previous_end is not None and x < previous_end):
                mark(a,b,"unusual_timing","invalid_or_overlapping_unit",segment_id=seg["id"],text=unit["text"])
            elif data["applied_language"] == "ko" and y-x >= RULES["long_ko_unit_ms"]:
                mark(x,y,"unusual_timing","long_unit",segment_id=seg["id"],text=unit["text"])
            if y is not None:
                previous_end = y if previous_end is None else max(previous_end,y)
        text = normalized(seg["text"]).casefold()
        pattern = None
        if re.search(r"(.)\1{7,}", text):
            pattern = "character_run"
        elif re.search(r"(.{8,80}?)\1{2,}", text):
            pattern = "phrase_run"
        elif min(len(text),len(previous)) >= 8 and SequenceMatcher(None,previous,text).ratio() >= RULES["adjacent_similarity"]:
            pattern = "adjacent_similar"
        if pattern:
            mark(a,b,"text_repetition",pattern,segment_id=seg["id"])
        previous = text
    regions = []
    for signal in sorted(signals, key=lambda s:(s["start_ms"], s["end_ms"])):
        if not regions or signal["start_ms"] >= regions[-1]["end_ms"]:
            regions.append(dict(start_ms=signal["start_ms"], end_ms=signal["end_ms"], signals=[]))
        region = regions[-1]
        region["end_ms"] = max(region["end_ms"], signal["end_ms"])
        region["signals"].append(signal)
    return dict(rules=RULES, sources=list(sources), timed_units=len(timed),
                coverage_level="unit_and_segment" if units else "segment_only",
                vad_available="vad_evidence" in data, regions=regions)


def review(args):
    folder = job_folder(args.get("job_id"))
    with locked(folder / ".lock"):
        state = existing(folder)
        rev = args.get("revision_id", state.get("revision_id"))
        result = revision(state, rev)
        response = dict(job_id=state["job_id"], revision_id=rev, **review_result(result),
                        candidates=list(state.get("candidates", {}).keys()))
        if "candidate_id" in args:
            from candidates import load_candidate
            candidate = load_candidate(state, job_uuid(args["candidate_id"]))
            base = revision(state, candidate["request"]["expected_revision_id"])
            response["candidate"] = candidate
            response["candidate_quality"] = candidate_review(base, candidate)
        return response


def candidate_review(base, candidate):
    """Evaluate the proposed center against only the speech evidence inside that center."""
    a,b = candidate["request"]["start_ms"],candidate["request"]["end_ms"]
    def clipped(rows):
        return [dict(start_ms=max(a,x), end_ms=min(b,y)) for x,y in map(bounds,rows) if a<y and x<b]
    view = dict(segments=candidate["comparison"]["proposed"],applied_language=base["applied_language"])
    if "vad_evidence" in base:
        view["vad_evidence"] = {"groups":[{"speech":clipped(g["speech"])} for g in base["vad_evidence"]["groups"]]}
    if "speaker_turns" in base:
        view["speaker_turns"] = clipped(base["speaker_turns"])
    return review_result(view)
