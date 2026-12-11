"""Run Community-1 on the full waveform and join only overlapping speech."""
import json

from local_models import SPEAKER_FOLDER, speaker_assets, require_files
from runtime import BASE


def label_segments(frame, segments):
    from whisperx.diarize import assign_word_speakers

    mapped = []
    for source in segments:
        words = []
        for unit in source.get("units", []):
            times = {}
            if unit["time_source"] == "aligned":
                times = {"start": unit["start_ms"]/1000, "end": unit["end_ms"]/1000}
            words.append(times)
        mapped.append(dict(start=source["start_ms"]/1000, end=source["end_ms"]/1000, words=words))
    assign_word_speakers(frame, {"segments": mapped}, fill_nearest=False)
    labeled = []
    for source, match in zip(segments, mapped, strict=True):
        segment = source | {"speaker": match.get("speaker")}
        if "units" in source:
            segment["units"] = [u | {"speaker": w.get("speaker")}
                                for u, w in zip(source["units"], match["words"], strict=True)]
        labeled.append(segment)
    return labeled


def diarize_audio(samples, base, settings, gpu=None):
    import torch
    from whisperx.diarize import DiarizationPipeline

    require_files(speaker_assets())
    torch.set_num_threads(settings["threads"])
    model = DiarizationPipeline(model_name=str(SPEAKER_FOLDER), device=gpu.device if gpu else "cpu")
    if gpu:
        gpu.observe(model.model._segmentation.model, "segmentation")
        gpu.observe(model.model._embedding.model_, "embedding")
    count = 2 if settings["speakers"] == 2 else None
    frame = model(samples, min_speakers=count, max_speakers=count)
    turns = []
    for row in frame.itertuples():
        start = max(0, round(row.start * 1000))
        end = min(base["duration_ms"], round(row.end * 1000))
        if start < end:
            turns.append(dict(start_ms=start, end_ms=end, speaker=row.speaker))
    versions = json.loads((BASE / "결과/검증 부품 기록.json").read_bytes())
    from compute_worker import torch_info
    model_ref = SPEAKER_FOLDER.name, versions[SPEAKER_FOLDER.name]["revision"]
    execution = gpu.record(*model_ref) if gpu else torch_info(next(model.model._segmentation.model.parameters()), *model_ref)
    execution["precision_source"] = "segmentation_model_parameter"
    return dict(stage_execution={"speakers":execution},segments=label_segments(frame, base["segments"]), speaker_turns=turns,
                speaker_model=SPEAKER_FOLDER.name, speaker_revision=versions[SPEAKER_FOLDER.name]["revision"],
                speaker_assignment="largest_total_overlap")
