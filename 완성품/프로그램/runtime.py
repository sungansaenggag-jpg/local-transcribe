"""Stage-one local runtime and its public option contract."""
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import subprocess
import sys

APP = Path(__file__).resolve().parent
BASE = APP.parent / "검증"
MODELS = BASE / "검증용 부품" / "2. 음성 인식 모델"
FOLDERS = {"turbo": "faster-whisper-large-v3-turbo", "large-v3": "faster-whisper-large-v3"}
RUNS = APP / "runs"
FORMATS = ["txt", "md", "srt"]
THREADS = min(4, os.process_cpu_count() or 1)
DEFAULTS = dict(model="turbo", export=FORMATS, language="ko", device="cpu",
                compute_type="int8", threads=THREADS, batch_size=1, beam_size=5,
                vad_method="pyannote", vad_onset=0.5, vad_offset=0.363,
                chunk_size=30, audio_track="auto", align="off", speakers="off")
PINS = {"whisperx": "3.8.7rc1", "torch": "2.8.0+cpu", "torchaudio": "2.8.0+cpu",
        "ctranslate2": "4.6.0", "faster-whisper": "1.2.0", "pyannote.audio": "4.0.4",
        "torchcodec": "0.7.0", "transformers": "4.57.6"}
REQUIRED = ("model.bin", "config.json", "tokenizer.json", "vocabulary.json",
            "preprocessor_config.json", "MODEL-SOURCE.json")


class Problem(Exception):
    def __init__(self, code, message, exit_code=2, **details):
        super().__init__(message)
        self.exit_code = exit_code
        self.info = dict(code=code, message=message, retryable=exit_code == 3, **details)


def ffbin():
    record = BASE / "결과" / "설치-FFmpeg.json"
    try:
        return BASE / json.loads(record.read_text("utf-8-sig"))["BinDirectory"]
    except (OSError, ValueError, KeyError) as exc:
        raise Problem("ENVIRONMENT_INVALID", "FFmpeg 설치 기록의 BinDirectory를 확인하세요.", 3,
                      file=str(record)) from exc


def fftool(name):
    exe = ffbin() / (name + ".exe")
    if not exe.is_file():
        raise Problem("ENVIRONMENT_INVALID", "검증한 FFmpeg 도구 폴더를 확인하세요.", 3, file=str(exe))
    return exe


def file_issues(model):
    from outputs import checksum
    folder = MODELS / FOLDERS[model]
    manifest = folder / "MODEL-SOURCE.json"
    missing = [str(folder / name) for name in REQUIRED if not (folder / name).is_file()]
    if missing:
        return missing
    try:
        inventory = json.loads(manifest.read_bytes())
        entries = {entry["path"]: entry for entry in inventory["files"]}
        issues = []
        for name in REQUIRED:
            if name == manifest.name:
                continue
            path = folder / name
            entry = entries[name]
            if path.stat().st_size != entry["size_bytes"]:
                issues.append(str(path))
            elif name != "model.bin" and entry.get("sha256") and checksum(path) != entry["sha256"]:
                issues.append(str(path))
        return issues
    except OSError as exc:
        return [str(exc.filename or manifest)]
    except (KeyError, ValueError, TypeError):
        return [str(manifest)]


def environment():
    try:
        import ctranslate2
        versions = {pkg: metadata.version(pkg) for pkg in PINS}
        compute = sorted(ctranslate2.get_supported_compute_types("cpu"))
    except (ImportError, OSError, RuntimeError) as exc:
        raise Problem("ENVIRONMENT_INVALID", "작업책상의 검증 가상환경과 CPU 라이브러리를 확인하세요.",
                      3, detail=str(exc)) from exc
    assets = Path(metadata.distribution("whisperx").locate_file("whisperx/assets"))
    files = [assets / "pytorch_model.bin", assets / "mel_filters.npz"]
    mismatch = [p for p in PINS if versions[p] != PINS[p]]
    for name in ("ffmpeg", "ffprobe"):
        check = subprocess.run([fftool(name), "-version"], capture_output=True)
        header = check.stdout.decode("utf-8", errors="replace").split()
        versions[name] = header[2] if check.returncode == 0 and len(header) >= 3 else "unknown"
        if versions[name].split("-")[0] != "7.1.1":
            mismatch.append(name)
    return dict(python=sys.version.split()[0], versions=versions,
                version_mismatch=mismatch, cpu_compute_types=compute,
                missing=[str(p) for p in files if not p.is_file()],
                model_missing={key: file_issues(key) for key in FOLDERS})


def ensure_ready(env, model):
    if env["model_missing"][model]:
        raise Problem("MODEL_MISSING", "표시된 모델 파일의 존재 여부, 크기와 설정 파일 해시를 확인하세요.", 3,
                      missing=env["model_missing"][model])
    if env["missing"] or env["version_mismatch"] or "int8" not in env["cpu_compute_types"]:
        raise Problem("ENVIRONMENT_INVALID", "검증한 CPU 환경과 로컬 파일을 확인하세요.", 3,
                      environment=env)


def schema():
    result = {}
    for key, value in DEFAULTS.items():
        choices = {"model": list(FOLDERS), "export": FORMATS, "language": ["ko", "en", "ja"],
                   "align": ["off", "word"], "speakers": ["off", "auto", 2]}
        allowed = choices.get(key, [value])
        kind = {str: "string", int: "integer", float: "number", list: "array"}[type(value)]
        result[key] = dict(type=["string", "integer"] if key == "speakers" else kind, allowed=allowed, default=value,
                           editable=key in choices,
                           verification="stage2_cpu" if key in ("align", "language", "speakers") else "stage1_cpu", execution_path="batch",
                           unit="seconds" if key == "chunk_size" else None,
                           stage=key if key in ("export", "align", "speakers") else "transcribe",
                           constraint="auto for a single stream, or an audio stream index from probe" if key == "audio_track"
                           else "unique subset, including []" if key == "export"
                           else "explicit transcription language" if key == "language"
                           else "requires local alignment model for requested language and punkt_tab" if key == "align"
                           else "requires local Community-1; independent of alignment" if key == "speakers"
                           else "installed local model" if key == "model" else "fixed")
    result["audio_track"].update(type=["string","integer"],editable=True,allowed_from="probe.tracks",verification="stage4_cpu")
    return result


def resolve(request):
    if not isinstance(request, dict):
        raise Problem("INVALID_INPUT", "settings에는 JSON 객체를 지정하세요.")
    spec = schema()
    for key, value in request.items():
        rule = spec.get(key)
        if rule and key == "export":
            valid = (isinstance(value, list) and all(v in FORMATS for v in value)
                     and len(value) == len(set(value)))
        elif key=="audio_track":
            valid = value=="auto" or (type(value) is int and value>=0)
        else:
            valid = rule and any(type(value) is type(item) and value == item for item in rule["allowed"])
        if not valid:
            raise Problem("UNSUPPORTED_OPTION", "허용 설정과 값을 확인하세요.",
                          field=key, rejected=value, allowed=rule["allowed"] if rule else [])
    return DEFAULTS | request


def capabilities(args):
    from local_models import optional_inventory
    from candidates import MAX_CENTER_MS, PADDING_MS, retry_vad_missing
    from quality import RULES
    env = environment()
    nonbatched = args.get("engine_id") == "faster-whisper" or args.get("execution_path") == "nonbatched"
    engine, path = ("faster-whisper","nonbatched") if nonbatched else ("whisperx","batch")
    for key, supported in (("engine_id", engine), ("execution_path", path), ("device", "cpu")):
        if key in args and args[key] != supported:
            raise Problem("UNSUPPORTED_OPTION", "등록된 실행 경로를 선택하세요.", field=key,
                          rejected=args[key], allowed=[supported])
    models = [resolve({"model": args["model"]})["model"]] if "model" in args else list(FOLDERS)
    available = {}
    for key in models:
        try:
            ensure_ready(env, key)
            available[key] = {"ready": True}
        except Problem as exc:
            available[key] = {"ready": False, "reason": exc.info}
    settings = schema() if not nonbatched else dict(
        model=dict(type="string", allowed=list(FOLDERS), default_from="job.model", editable=True),
        vad=dict(type="string", allowed=["on","off"], default="on", editable=True,
                 constraint="on requires bundled Silero ONNX", missing_for_on=retry_vad_missing()),
        language=dict(type="string", allowed=["ko","en","ja"], default_from="job.language", editable=False),
        compute_type=dict(default="int8", editable=False), threads=dict(default_from="job.threads", editable=False),
        beam_size=dict(default=5, editable=False), temperature=dict(default=0, editable=False),
        condition_on_previous_text=dict(default=False, editable=False), word_timestamps=dict(default=True, editable=False))
    return dict(schema_version="4", settings_schema_version="1" if nonbatched else "3",
                engine_id=engine, execution_path=path, device="cpu",
                settings=settings, models=available, optional_features=optional_inventory(), environment=env,
                desktop_tools=["probe","list-jobs","view","preview","reconnect-source","presets","save-preset","cancel","resume"],
                quality_tools=dict(commands=["review","retry-segment","apply-candidate","restore-revision"],
                                   retry_engine="faster-whisper", retry_path="nonbatched", max_center_ms=MAX_CENTER_MS,
                                   padding_ms=PADDING_MS, rules=RULES, apply_requires_expected_revision=True))
