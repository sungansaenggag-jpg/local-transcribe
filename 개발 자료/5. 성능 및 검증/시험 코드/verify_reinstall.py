"""Build a clean local installation at a different absolute path and exercise real faults only there."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from job_artifacts import read_record
from outputs import checksum
from runtime import APP, BASE
from verify_stage1 import DATA

TARGET = APP / "checks" / "재현" / "작업책상"
PROGRAM = TARGET / "프로그램"
RUNTIME = TARGET / "검증"
PYTHON = RUNTIME / ".venv/Scripts/python.exe"
EVIDENCE = APP / "checks/endurance/reinstall.json"


def prepare():
    PROGRAM.mkdir(parents=True, exist_ok=True)
    files = [*APP.glob("*.py"), APP/"desktop.pyw", APP/"로컬 전사.exe", APP/"home_art.png",
             APP/"local-transcribe.ico", APP/"windows-cpu.lock", APP/"asset-sha256.json"]
    for file in files:
        shutil.copy2(file, PROGRAM/file.name)
    inventory = json.loads((APP/"asset-sha256.json").read_bytes())
    for relative in inventory:
        dest = RUNTIME/relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(BASE/relative, dest)
    for name in ["02-한국어-두화자.wav", "05-en_us.wav"]:
        dest = RUNTIME/"시험 음성"/name
        dest.parent.mkdir(exist_ok=True)
        shutil.copy2(DATA/name, dest)
    (PROGRAM/"checks/endurance").mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, "-m", "venv", str(PYTHON.parents[1])], check=True)
    wheels = APP/"checks/stage5-install/wheels"
    subprocess.run([PYTHON,"-m","pip","install","--disable-pip-version-check","--no-index","--require-hashes",
                    "--find-links",wheels,"-r",PROGRAM/"windows-cpu.lock"],check=True)
    subprocess.run([PYTHON,"-m","pip","check"],check=True)
    info = subprocess.check_output([PYTHON,"-X","utf8","-c","import sys,sysconfig; "
                                   "assert sys.prefix!=sys.base_prefix; print(sysconfig.get_path('purelib'))"], encoding="utf-8")
    assert Path(info.strip()).is_relative_to(PYTHON.parents[1])


def cli(cmd, req, code=0):
    cache = TARGET/"시험 사용자 캐시"
    env = os.environ | {
        "HF_HOME":str(cache/"hf"), "HF_HUB_CACHE":str(cache/"hf/hub"),
        "HUGGINGFACE_HUB_CACHE":str(cache/"hf/hub"), "TRANSFORMERS_CACHE":str(cache/"transformers"),
        "XDG_CACHE_HOME":str(cache/"xdg"), "MPLCONFIGDIR":str(cache/"matplotlib"),
    }
    p = subprocess.run([PYTHON, PROGRAM/"cli.py",cmd,"-"],input=json.dumps(req).encode(),capture_output=True,env=env)
    s = json.loads(p.stdout)
    assert p.returncode == code, (s, p.stderr[-600:])
    return s


@contextmanager
def fault(path, invalid=None):
    assert path.is_relative_to(TARGET)
    backup = path.with_name(path.name+".stage5-backup")
    if backup.exists():
        raise RuntimeError(f"Unfinished fault test at {backup}")
    path.rename(backup)
    try:
        if invalid is not None:
            path.write_bytes(invalid)
        yield
    finally:
        os.replace(backup,path)


def verify():
    probe = subprocess.check_output([PYTHON, PROGRAM/"verify_network_boundary.py"])
    network = json.loads(probe)
    assert network["token"]["appcontainer"]
    assert not {f"S-1-15-3-{n}" for n in (1,2,3)}.intersection(network["token"]["capabilities"])
    assert network["sockets"]["1.1.1.1/SOCK_STREAM"]["winerror"] == 10013
    assert isinstance(network["public_dns"],dict), network["public_dns"]
    baseline = json.loads((APP/"4단계 측정값.json").read_bytes())
    original = next(item for item in baseline["stage2"] if item["input"].startswith("02")
                    and item["settings"].get("speakers")==2)
    state = read_record(APP/"runs"/original["job_id"])
    approved = json.loads(Path(state["files"]["json"]).read_bytes())
    ready = cli("doctor",{})
    assert ready["ready"]
    audio = RUNTIME/"시험 음성/02-한국어-두화자.wav"
    req = dict(input=str(audio),settings=dict(align="word",speakers=2))
    done = cli("transcribe",req)
    result = json.loads(Path(done["files"]["json"]).read_bytes())
    assert done["status"]=="completed" and set(done["files"])=={"json","md","txt","srt"}
    assert result["segments"]==approved["segments"] and result["speaker_turns"]==approved["speaker_turns"]
    assert all(Path(f).is_relative_to(PROGRAM) for f in done["files"].values())
    record = dict(job_id=done["job_id"], approved=original["job_id"], settings=req["settings"], files=list(done["files"]),
                  network=network, optional=done["optional_stages"], cases={})
    EVIDENCE.write_text(json.dumps(record,indent=2),"utf-8")
    def case(name, outcome):
        record["cases"][name] = outcome
        EVIDENCE.write_text(json.dumps(record,indent=2),"utf-8")
        print("PASS", name, flush=True)

    def assert_old():
        view = cli("view",dict(job_id=done["job_id"]))
        assert view["result"]["segments"]==approved["segments"]
        assert cli("export",dict(job_id=done["job_id"],revision_id=done["revision_id"]))["files"]==done["files"]
    model = RUNTIME/"검증용 부품/2. 음성 인식 모델/faster-whisper-large-v3-turbo/model.bin"
    with fault(model):
        s = cli("transcribe",req,3)
        assert s["error"]["code"]=="MODEL_MISSING"
        assert_old()
        case("missing_model",s["error"]["code"])
    from verify_installation import verify as audit
    relative = model.relative_to(RUNTIME).as_posix()
    expected = json.loads((PROGRAM/"asset-sha256.json").read_bytes())[relative]
    # This file is an independent byte copy made by prepare(), never a link to the model store.
    assert not model.samefile(BASE/relative)
    with model.open("r+b") as stream:
        stream.seek(-1,2)
        offset = stream.tell()
        original = stream.read(1)
        try:
            stream.seek(offset)
            stream.write(bytes([original[0]^1]))
            stream.flush()
            assert audit(RUNTIME,{relative:expected})["issues"][0]["problem"]=="SHA256_MISMATCH"
        finally:
            stream.seek(offset)
            stream.write(original)
    assert checksum(model)==expected
    case("same_size_weight","SHA256_MISMATCH, restored byte and verified original SHA256")
    manifest = RUNTIME/"검증용 부품/2. 음성 인식 모델/faster-whisper-large-v3-turbo/config.json"
    data = manifest.read_bytes()
    with fault(manifest,b"!" + data[1:]):
        relative = manifest.relative_to(RUNTIME).as_posix()
        audit_result = audit(RUNTIME, {relative:json.loads((PROGRAM/"asset-sha256.json").read_bytes())[relative]})
        assert not audit_result["ready"]
        corrupted = cli("transcribe",req,3)
        assert corrupted["status"]=="failed" and corrupted["error"]["code"]=="MODEL_MISSING"
        assert str(manifest) in corrupted["error"]["missing"]
        assert_old()
        case("same_size_model_config",[audit_result["issues"][0]["problem"],corrupted["error"]["code"]])
    ff = RUNTIME/"결과/설치-FFmpeg.json"
    with fault(ff,b"{incomplete"):
        s = cli("doctor",{},3)
        assert s["error"]["code"]=="ENVIRONMENT_INVALID"
        assert_old()
        case("broken_runtime_record",s["error"]["code"])
    pkg = next((PYTHON.parents[1]/"Lib/site-packages").glob("torchcodec-*.dist-info"))
    with fault(pkg):
        s = cli("doctor",{},3)
        assert s["error"]["code"] == "ENVIRONMENT_INVALID"
        assert_old()
        case("missing_package_metadata",s["error"]["code"])
    punkt = RUNTIME/"데이터/nltk_data/tokenizers/punkt_tab/english/ortho_context.tab"
    with fault(punkt):
        s=cli("transcribe",dict(input=str(RUNTIME/"시험 음성/05-en_us.wav"),
                                 settings=dict(language="en",align="word")),3)
        assert s["status"]=="partial" and s["error"]["code"]=="MODEL_MISSING"
        assert str(punkt) in s["error"]["missing"]
        assert checksum(s["checkpoints"]["transcribe"]["json"])==s["checkpoints"]["transcribe"]["sha256"]
        case("missing_punkt",[s["status"],s["error"]["code"],punkt.relative_to(RUNTIME).as_posix()])
    speaker_config = RUNTIME/"검증용 부품/4. 화자 분리 모델/pyannote-speaker-diarization-community-1/config.yaml"
    with fault(speaker_config,b"pipeline: ["):
        s=cli("transcribe",dict(input=str(RUNTIME/"시험 음성/05-en_us.wav"),
                                settings=dict(language="en",speakers="auto")),3)
        assert s["status"]=="partial" and s["optional_stages"]["speakers"]["status"]=="failed"
        draft=s["checkpoints"]["transcribe"]
        assert checksum(draft["json"])==draft["sha256"] and set(s["files"])=={"json","md","txt","srt"}
        case("damaged_speaker_config",[s["status"],s["error"]["code"]])
        assert_old()
    assert cli("doctor",{})["ready"]
    first = done["checkpoints"]["transcribe"]
    with fault(Path(first["json"])):
        s = cli("view",dict(job_id=done["job_id"],revision_id=first["revision_id"]),5)
        assert s["error"]["code"] == "REVISION_CONFLICT"
        assert_old()
        case("missing_old_checkpoint",s["error"]["code"])
    from verify_stage1 import invoke
    previous=invoke("view",dict(job_id=state["job_id"],revision_id=state["revision_id"]))
    assert previous["result"]["segments"]==approved["segments"]
    assert checksum(state["files"]["json"])==state["result_sha256"]
    case("original_environment_reopened_approved_revision",state["revision_id"])
    cache = TARGET/"시험 사용자 캐시"
    record["model_cache_bytes"] = {name:sum(p.stat().st_size for p in (cache/name).rglob("*") if p.is_file())
                                   for name in ("hf","transformers")}
    EVIDENCE.write_text(json.dumps(record,indent=2),"utf-8")
    print("PASS clean install, offline parity and faults",done["job_id"],flush=True)


if __name__=="__main__":
    {"prepare":prepare,"verify":verify}[sys.argv[1]]()
