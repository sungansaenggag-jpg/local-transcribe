"""Attach word/character times without losing the ASR text on alignment fallback."""
from difflib import SequenceMatcher
import math
import re

from local_models import ALIGN_MODELS, alignment_assets, alignment_folder, alignment_version, require_files


def matching_units(text, words, language, duration):
    pattern = r"\S" if language == "ja" else r"\S+"
    units = [dict(text=m[0], char_start=m.start(), char_end=m.end(), start_ms=None,
                  end_ms=None, score=None, time_source="unknown") for m in re.finditer(pattern, text)]
    matcher = SequenceMatcher(None, [u["text"] for u in units], [w["word"] for w in words], autojunk=False)
    for i, j, size in matcher.get_matching_blocks():
        for unit, word in zip(units[i:i+size], words[j:j+size]):
            bounds = [word.get(k) for k in ("start", "end")]
            if any(v is None or not math.isfinite(v) for v in bounds):
                continue
            start, end = (round(v * 1000) for v in bounds)
            if 0 <= start < end <= duration:
                score = word.get("score")
                unit.update(start_ms=start, end_ms=end, score=score,
                            time_source="aligned" if score is not None else "possibly_interpolated")
    return units


def align_segment(segment, rows, language, duration):
    text = segment["text"]
    pieces = []
    cursor = 0
    for row in rows:
        phrase = row["text"].strip()
        pos = text.find(phrase, cursor)
        if not phrase or pos < 0 or text[cursor:pos].strip():
            break
        units = matching_units(phrase, row.get("words", []), language, duration)
        if not units or units[0]["start_ms"] is None or units[-1]["end_ms"] is None:
            break
        start, end = units[0]["start_ms"], units[-1]["end_ms"]
        if end <= start or (pieces and start < pieces[-1]["start_ms"]):
            break
        time_source = ("aligned" if units[0]["time_source"] == units[-1]["time_source"] == "aligned"
                       else "possibly_interpolated")
        pieces.append(dict(id=f"{segment['id']}.{len(pieces)+1}", asr_segment_id=segment["id"],
                           text=phrase, start_ms=start, end_ms=end, time_source=time_source, units=units))
        cursor = pos + len(phrase)
    else:
        if pieces and not text[cursor:].strip():
            return pieces
    words = [w for row in rows for w in row.get("words", [])]
    return [segment | dict(asr_segment_id=segment["id"], units=matching_units(text, words, language, duration))]


def align_audio(samples, base, settings, gpu=None):
    import nltk
    import torch
    from whisperx.alignment import align, load_align_model

    language = settings["language"]
    require_files(alignment_assets(language))
    # Resolve Punkt locally before WhisperX's internal fallback can request a download.
    nltk.data.load("tokenizers/punkt_tab/english.pickle")
    torch.set_num_threads(settings["threads"])
    folder = alignment_folder(language)
    name = ALIGN_MODELS[language] if language == "en" else str(folder)
    device = gpu.device if gpu else "cpu"
    model, metadata = load_align_model(language, device, model_name=name, model_dir=str(folder),
                                       model_cache_only=True)
    if gpu:
        gpu.observe(model, "acoustic")
    segments = []
    for segment in base["segments"]:
        source = dict(text=segment["text"], start=segment["start_ms"]/1000, end=segment["end_ms"]/1000)
        aligned = align([source], model, metadata, samples, device, interpolate_method="nearest")
        segments.extend(align_segment(segment, aligned["segments"], language, base["duration_ms"]))
    from compute_worker import torch_info
    model_ref = ALIGN_MODELS[language], alignment_version(language)
    execution = gpu.record(*model_ref) if gpu else torch_info(next(model.parameters()), *model_ref)
    return dict(stage_execution={"align":execution},segments=segments, alignment_language=language, alignment_model=ALIGN_MODELS[language],
                alignment_revision=alignment_version(language), unit_type="character" if language == "ja" else "word")
