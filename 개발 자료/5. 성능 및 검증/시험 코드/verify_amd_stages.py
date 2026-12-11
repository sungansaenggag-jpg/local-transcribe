"""Exercise the packaged E route on a public fixture in a NEW job store."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
APP = HERE.parents[2] / "완성품/프로그램"
FIXTURE = HERE.parent / "시험 자료"


def cli(command, request, env):
    process = subprocess.run([sys.executable, "-B", "-X", "utf8", APP / "cli.py", command, "-"],
                             input=json.dumps(request).encode(), stdout=subprocess.PIPE, env=env)
    reply = json.loads(process.stdout)
    if process.returncode or reply.get("error"):
        raise RuntimeError(reply.get("error") or process.returncode)
    return reply


def verify(lang, job):
    from outputs import verify_exports

    raw = Path(job["files"]["json"]).read_bytes()
    result = json.loads(raw)
    verify_exports(job["files"], result)
    execution = result["stage_execution"]
    if hashlib.sha256(raw).hexdigest() != job["result_sha256"] or set(job["files"]) != {"json", "md", "txt", "srt"}:
        raise RuntimeError("출력 무결성 또는 형식이 다릅니다.")
    expected = ("align", "speakers") if lang == "ko" else ("align",)
    for stage in expected:
        record = execution[stage]
        if (record["backend"] != "torch-rocm" or record["cpu_fallback"]
                or not record["gpu_forwards"] or not all(record["gpu_forwards"].values())):
            raise RuntimeError("GPU 순전파 증거를 확인하세요.")
    asr = execution["transcribe"]
    if asr["backend"] != "amd-rocm" or asr["actual_precision"] != "float16" or asr["cpu_fallback"]:
        raise RuntimeError("GPU 전사 실행 기록을 확인하세요.")


def main():
    sys.path.insert(0, str(APP))
    parser = argparse.ArgumentParser()
    parser.add_argument("runs", type=Path, help="새로 만들 검증 작업 폴더")
    args = parser.parse_args()
    args.runs.mkdir(parents=True, exist_ok=False)
    env = os.environ | {"LOCAL_TRANSCRIBE_RUNS": str(args.runs.resolve())}
    if not cli("devices", {"test": True}, env)["devices"]["amd-rocm"]["ready"]:
        raise RuntimeError("AMD 전사 진단을 확인하세요.")
    for lang, name in (("ko", "02-한국어-두화자.wav"), ("en", "05-en_us.wav"), ("ja", "05-ja_jp.wav")):
        settings = dict(language=lang, device="amd-rocm", align="word", align_device="amd-rocm")
        if lang == "ko":
            settings.update(speakers="auto", speakers_device="amd-rocm")
        job = cli("transcribe", {"settings": settings, "input": str(FIXTURE / name)}, env)
        verify(lang, job)
        print(lang, job["job_id"], job["result_sha256"], flush=True)


if __name__ == "__main__":
    main()
