"""Explicit local inference check on public fixtures in a new, private test job store."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

import configure as cpu
from profile_install import PROFILES, target_for


def smoke(profile, target, pci=None):
    python = target_for("cpu", cpu.BASE) / "Scripts/python.exe"
    if not python.is_file():
        raise ValueError("먼저 CPU 기본 환경을 구성하세요.")
    folder = cpu.BASE / "설치 진단"
    if not folder.resolve().is_relative_to(cpu.BASE.resolve()):
        raise ValueError("진단 저장 경로를 확인하세요.")
    folder.mkdir(parents=True, exist_ok=True)
    runs = Path(tempfile.mkdtemp(prefix=profile+"-", dir=folder))
    env = os.environ | {"LOCAL_TRANSCRIBE_COMPONENTS":str(cpu.BASE), "LOCAL_TRANSCRIBE_RUNS":str(runs),
                        "PYTHONDONTWRITEBYTECODE":"1", "HF_HUB_OFFLINE":"1", "TRANSFORMERS_OFFLINE":"1",
                        "PYANNOTE_METRICS_ENABLED":"0"}
    variable = PROFILES[profile][1]
    if variable:
        env[variable] = str(target)
    report = dict(profile=profile, store=str(runs), inference="failed", quality="unverified")

    def cli(command, request):
        proc = subprocess.run([python, "-B", "-X", "utf8", cpu.APP/"cli.py", command, "-"],
                              input=json.dumps(request).encode(), capture_output=True, env=env)
        response = json.loads(proc.stdout)
        if proc.returncode or response["status"] != "completed":
            raise ValueError(str(response.get("error") or response.get("status")))
        return response

    try:
        if profile in ("amd-asr","nvidia-cuda"):
            backend = "amd-rocm" if profile == "amd-asr" else "nvidia-cuda"
            request = dict(backend=backend, model="turbo", test=True)
            if pci:
                request["pci"] = pci
            row = cli("devices",request)["devices"][backend]
            if not (row.get("ready") and row.get("actual") == "float16" and row.get("segments",0) > 0):
                raise ValueError(str(row.get("code") or "GPU_INFERENCE_UNVERIFIED"))
            report.update(tested="Turbo FP16 ASR", physical_devices=row["devices"], device_index=row["device_index"],
                          segments=row["segments"], inference="passed")
        else:
            fx = cpu.PRODUCT.parent / "개발 자료/5. 성능 및 검증/시험 자료"
            align = profile == "amd-stages"
            fixture = cpu.load(fx/"시험 음성 기준.json")["dialogue" if align else "en_us"]
            audio = fx / fixture["audio"]
            with audio.open("rb") as stream:
                if hashlib.file_digest(stream,"sha256").hexdigest()!=fixture["sha256"]:
                    raise ValueError("공개 시험 음원의 SHA-256이 다릅니다.")
            settings = dict(language="ko" if align else "en", device="cpu", model="turbo")
            if align:
                settings.update(align="word", speakers=2, align_device="amd-rocm", speakers_device="amd-rocm")
            job = cli("transcribe",dict(input=str(audio), settings=settings))
            data = Path(job["files"]["json"]).read_bytes()
            if hashlib.sha256(data).hexdigest()!=job["result_sha256"]:
                raise ValueError("결과판 SHA-256이 다릅니다.")
            doc = json.loads(data)
            observed = doc["stage_execution"]
            if not doc["segments"] or observed["transcribe"]["actual_device"] != "cpu":
                raise ValueError("실제 CPU 전사 결과를 확인하세요.")
            if align:
                for stage, names in (("align",("acoustic",)), ("speakers",("segmentation","embedding"))):
                    record = observed[stage]
                    if (record.get("backend")!="torch-rocm" or record.get("cpu_fallback")
                            or not all(record.get("gpu_forwards",{}).get(name,0)>0 for name in names)):
                        raise ValueError(stage+" GPU 순전파 증거가 부족합니다.")
            report.update(job_id=job["job_id"], result_sha256=job["result_sha256"],
                          tested=list(observed), stage_execution=observed, inference="passed")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        report["error"] = str(exc)
    (runs/"setup-smoke.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    print(json.dumps(report,ensure_ascii=True,indent=2))
    if report["inference"] != "passed":
        raise ValueError("실제 추론을 확인하지 못했습니다. 위 진단을 확인하세요.")
