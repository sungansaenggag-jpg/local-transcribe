"""Decode only the prepared PCM window with the pinned non-batched engine."""
from runtime import FOLDERS


def retry_audio(samples, request, settings):
    from faster_whisper import WhisperModel
    model = WhisperModel("./"+FOLDERS[settings["model"]], device="cpu", compute_type="int8",
                         cpu_threads=settings["threads"], local_files_only=True)
    use_vad = request["vad"] == "on"
    iterator, info = model.transcribe(samples, language=settings["language"], task="transcribe",
                                     beam_size=settings["beam_size"], temperature=0.0,
                                     condition_on_previous_text=False, word_timestamps=True,
                                     vad_filter=use_vad)
    segments = []
    offset = request["read_start_ms"]
    for row in iterator:
        words = [dict(text=w.word, start_ms=offset+round(w.start*1000), end_ms=offset+round(w.end*1000))
                 for w in row.words or []]
        segments.append(dict(text=row.text, start_ms=offset+round(row.start*1000),
                             end_ms=offset+round(row.end*1000), words=words))
    return dict(segments=segments, applied_language=info.language)
