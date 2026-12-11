"""Public offline diagnostic sample from the approved Korean fixture inventory."""
from runtime import APP, BASE

AUDIO_NAME = "06-한국어-숫자와고유명사.wav"
AUDIO_HASH = "43d7c9a076616d733ffd40d256f5bd8262a1d8d612336fa1a83d5362668558ac"


def fixture_path():
    installed = BASE/"시험 음성"/AUDIO_NAME
    if installed.is_file():
        return installed
    return APP.parents[1]/"개발 자료/5. 성능 및 검증/시험 자료"/AUDIO_NAME


def infer(folder, audio, index):
    import os
    import unicodedata
    import wave
    from amd_runtime import require
    import numpy as np
    from faster_whisper import WhisperModel
    with wave.open(str(audio), "rb") as stream:
        require((stream.getframerate(), stream.getnchannels(), stream.getsampwidth()) == (16000, 1, 2),
                "Unexpected fixture format")
        pcm = np.frombuffer(stream.readframes(134400), dtype="<i2").astype(np.float32) / 32768
    os.chdir(folder.parent)
    model = WhisperModel("./" + folder.name, device="cuda", device_index=index, compute_type="float16",
                         cpu_threads=4, local_files_only=True)
    core = model.model
    require(core.device == "cuda" and core.compute_type == "float16" and index in core.device_index,
            "Unexpected effective model device or precision")
    segments, _ = model.transcribe(pcm, language="ko", beam_size=5, temperature=0,
                                   vad_filter=False, condition_on_previous_text=False)
    rows = list(segments)
    text = "".join(unicodedata.normalize("NFC", r.text) for r in rows).replace(" ", "")
    require(rows and "소방" in text and "불을" in text, "Public fixture did not produce the expected anchors")
    return core.compute_type, len(rows)
