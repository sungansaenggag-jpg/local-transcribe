"""Acceptance measurements for the known short fixtures, with fresh CLI jobs."""
import json
import html
from collections import Counter
from itertools import permutations
from pathlib import Path
import re
import wave
from uuid import uuid4

from outputs import checksum
from runtime import APP, BASE
from score import score
from verify_stage1 import invoke

DATA = BASE / "시험 음성"


def compact(text):
    return "".join(text.split())


def audio_coverage(filename, segments):
    """Independent check of utterance location, not a word-timing reference."""
    import numpy as np

    with wave.open(str(DATA / filename), "rb") as wav:
        assert wav.getframerate() == 16000 and wav.getnchannels() == 1 and wav.getsampwidth() == 2
        pcm = np.frombuffer(wav.readframes(wav.getnframes()), "<i2").astype(float)
    frames = pcm[:len(pcm)//320*320].reshape(-1, 320)
    rms = np.sqrt((frames**2).mean(axis=1))
    active = np.flatnonzero(rms > rms.max()*0.05)*20+10
    covered = sum(any(s["start_ms"] <= t < s["end_ms"] for s in segments) for t in active)
    return dict(active_frames=len(active), covered_frames=int(covered),
                percent=round(100*float(covered)/len(active), 1))


def units(result):
    return [unit for seg in result["segments"] for unit in seg.get("units", [])]


def measure(filename, **settings):
    state = invoke("transcribe", {"input": str(DATA/filename), "settings": settings})
    return inspect_result(filename, settings, state)


def inspect_result(filename, settings, state):
    assert state["status"] == "completed", state["error"]
    base = state["checkpoints"]["transcribe"]
    assert checksum(Path(base["json"])) == base["sha256"]
    draft = json.loads(Path(base["json"]).read_bytes())
    result = json.loads(Path(state["files"]["json"]).read_bytes())
    text = "".join(s["text"] for s in result["segments"])
    assert compact(text) == compact("".join(s["text"] for s in draft["segments"]))
    lang = settings.get("language", "ko")
    assert result["applied_language"] == lang and result["detected_language"] is None
    assert result["alignment_language"] == (lang if settings.get("align") == "word" else None)
    assert all(0 <= s["start_ms"] < s["end_ms"] <= result["duration_ms"] for s in result["segments"])
    if settings.get("align") == "word":
        assert result["unit_type"] == ("character" if lang == "ja" else "word")
        starts = [u["start_ms"] for u in units(result) if u["start_ms"] is not None]
        assert starts == sorted(starts) and starts
        for unit in units(result):
            if unit["time_source"] == "unknown":
                assert unit["start_ms"] is None and unit["end_ms"] is None
            else:
                assert 0 <= unit["start_ms"] < unit["end_ms"] <= result["duration_ms"]
    reexport = invoke("export", dict(job_id=state["job_id"], revision_id=state["revision_id"]))
    assert reexport["files"] == state["files"]
    txt, md, srt = [Path(state["files"][fmt]).read_text("utf-8") for fmt in ("txt", "md", "srt")]
    cues = [cue.split("\n", 2)[2] for cue in srt.strip().split("\n\n")]
    speaker_prefix = r"^\[(?:SPEAKER_\d+|화자 미상|여러 화자)\] "
    plain = "".join(re.sub(speaker_prefix, "", cue) for cue in cues)
    assert compact(plain) == compact(text)
    md_rows = md.strip().split("\n\n")
    txt_rows = txt.strip().splitlines()
    assert len(md_rows) == len(txt_rows) == len(cues)
    for block, md_row, line, cue in zip(srt.strip().split("\n\n"), md_rows, txt_rows, cues, strict=True):
        interval = block.splitlines()[1].replace(",", ".").replace(" --> ", " – ")
        header, content = md_row.split("\n", 1)
        assert header.strip() == f"**{interval}**"
        assert html.unescape(re.sub(r"\\(.)", r"\1", content)) == cue
        expected = f"[{interval}] " + cue if (settings.get("align") == "word" or
                                               settings.get("speakers", "off") != "off") else cue
        assert line == expected
    for key in ("txt", "md", "srt"):
        assert state["files"][key].endswith("."+key)
    if settings.get("speakers", "off") != "off":
        assert result["speaker_turns"]
        assert all("SPEAKER_" in output for output in (txt, md, srt))
    if settings.get("align") == "word" or settings.get("speakers", "off") != "off":
        assert all("00:00:" in output for output in (txt, md, srt))
    ref = (DATA/filename).with_suffix(".txt").read_text("utf-8-sig")
    report = dict(input=filename, settings=settings, job_id=state["job_id"], revision_id=state["revision_id"],
                  stages=state["optional_stages"], seconds=state["processing_seconds"], cues=len(cues),
                  units=dict(Counter(u["time_source"] for u in units(result))),
                  reference_score=score(ref.lower(), text.lower()))
    print(filename, settings, state["status"], flush=True)
    if lang in ("en", "ja") and result["alignment_language"]:
        report["audio_coverage"] = audio_coverage(filename, result["segments"])
    return report, result


def marker_scores(result, reference):
    found = []
    for marker in reference:
        word = next((u for u in units(result) if u["text"] == marker["word"]), None)
        errors = None
        if word and word["start_ms"] is not None:
            errors = [round(word[key+"_ms"]-1000*marker[key], 1) for key in ("start", "end")]
        found.append(dict(word=marker["word"], error_ms=errors, passed=bool(errors and max(map(abs, errors)) <= 500),
                          status="missing_asr" if not word else word["time_source"]))
    return found


def predicted(turn, spans):
    totals = Counter()
    for seg in spans:
        if seg.get("speaker") and seg["start_ms"] is not None:
            overlap = min(1000*turn["end"], seg["end_ms"])-max(1000*turn["start"], seg["start_ms"])
            if overlap > 0:
                totals[seg["speaker"]] += overlap
    return totals.most_common(1)[0][0] if totals else None


def turn_scores(result, turns):
    labels = sorted({s["speaker"] for s in result["speaker_turns"]})
    actual = [t["speaker"] for t in turns]
    assert len(labels) == 2
    direct = [predicted(t, result["speaker_turns"]) for t in turns]
    maps = [dict(zip(labels, p)) for p in permutations(sorted(set(actual)))]
    mapping = max(maps, key=lambda m: sum(m.get(x) == y for x,y in zip(direct, actual)))
    integrated = [predicted(t, units(result)) for t in turns] if "unit_type" in result else []
    return dict(mapping=mapping, reference=actual, diarization=[mapping.get(x) for x in direct],
                direct_matches=sum(mapping.get(x) == y for x,y in zip(direct, actual)),
                integrated=[mapping.get(x) for x in integrated],
                integrated_matches=sum(mapping.get(x) == y for x,y in zip(integrated, actual)) if integrated else None)


def main():
    report = []
    path = APP / "checks" / f"stage2-{uuid4()}.json"
    path.parent.mkdir(exist_ok=True)
    refs = json.loads((DATA/"시험 음성 기준.json").read_bytes())
    cases = [("01-한국어-시간기준.wav", {"align": "word"})]
    for lang, name in (("en", "05-en_us.wav"), ("ja", "05-ja_jp.wav")):
        cases += [(name, {"language": lang, "align": mode}) for mode in ("off", "word")]
    cases += [("02-한국어-두화자.wav", {"speakers": "auto"}),
              ("02-한국어-두화자.wav", {"align": "word", "speakers": 2})]
    cases += [(name, {"language": lang, "align": "word", "model": "large-v3"})
              for lang, name in (("en", "05-en_us.wav"), ("ja", "05-ja_jp.wav"))]
    for name, settings in cases:
        row, result = measure(name, **settings)
        if name.startswith("01"):
            row["markers"] = marker_scores(result, refs["controlled"]["word_markers"])
            assert sum(m["passed"] for m in row["markers"]) >= 6
        if name.startswith("02"):
            row["turns"] = turn_scores(result, refs["dialogue"]["turns"])
            assert row["turns"]["direct_matches"] >= 7
        report.append(row)
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print(path)


if __name__ == "__main__":
    main()
