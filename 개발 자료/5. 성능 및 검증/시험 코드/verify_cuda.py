"""Physical Windows CUDA acceptance and an independent missing-environment recovery trial."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from verify_amd_stages import APP, FIXTURE

CUDA = "nvidia-cuda"
FORMATS = {"json", "md", "txt", "srt"}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def cli(command, request, env, expected="completed"):
    process = subprocess.run([sys.executable, "-B", "-X", "utf8", APP / "cli.py", command, "-"],
                             input=json.dumps(request).encode(), stdout=subprocess.PIPE, env=env)
    reply = json.loads(process.stdout)
    require(reply["status"] == expected and (process.returncode == 0) == (expected == "completed"),
            f"{command}: {reply.get('status')} {reply.get('error')}")
    return reply


def verified_card(report, model, pci):
    from runtime import FOLDERS
    require(report.get("ready") is True and report.get("step") == "completed"
            and report.get("backend") == "CTranslate2 CUDA" and report.get("vendor") == "NVIDIA"
            and report.get("model_folder") == FOLDERS[model] and report.get("actual") == "float16"
            and report.get("segments", 0) > 0, "해당 모델의 CUDA 실제 전사 진단이 통과해야 합니다.")
    cards = [d for d in report["devices"] if d["index"] == report["device_index"]]
    require(len(cards) == 1 and cards[0].get("pci") and cards[0].get("bytes", 0) > 0,
            "하나의 물리 GPU를 식별해야 합니다.")
    if pci:
        require(cards[0]["pci"].lower() == pci.lower(), "요청한 PCI 장치와 다릅니다.")
    return cards[0]


def check_execution(record, stage, card, model):
    asr = stage in ("transcribe", "retry")
    require(record["requested_device"] == CUDA and record["cpu_fallback"] is False,
            f"{stage}: CUDA 요청과 대체 실행 여부를 확인하세요.")
    require(record["backend"] == (CUDA if asr else "torch-cuda"),
            f"{stage}: 실제 백엔드가 다릅니다.")
    actual = record["physical_device"]
    require(all(actual.get(k) == card[k] for k in ("index", "pci", "name", "bytes")),
            f"{stage}: 진단과 물리 장치가 다릅니다.")
    actual_devices = {"cuda", f"cuda:{card['index']}"} if asr else {f"cuda:{card['index']}"}
    require(record["actual_device"] in actual_devices and record["versions"] and record["model_revision"],
            f"{stage}: 장치, 모델, 라이브러리 버전 기록을 확인하세요.")
    if asr:
        require(record["model"] == model and record["actual_precision"] == "float16",
                f"{stage}: 모델 또는 실제 정밀도가 다릅니다.")
    else:
        names = ("acoustic",) if stage == "align" else ("segmentation", "embedding")
        require(record["actual_precision"] == "torch.float32"
                and all(record["gpu_forwards"].get(k, 0) > 0 for k in names),
                f"{stage}: 지정 장치에서의 실제 FP32 순전파를 확인하세요.")


def job_result(job):
    from outputs import checksum, verify_exports
    require(set(job["files"]) == FORMATS, "네 가지 결과 파일이 필요합니다.")
    path = Path(job["files"]["json"])
    require(checksum(path) == job["result_sha256"], "결과 SHA-256이 다릅니다.")
    result = json.loads(path.read_bytes())
    require(result["revision_id"] == job["revision_id"], "결과 판이 다릅니다.")
    verify_exports(job["files"], result)
    return result


def fixture_path(info):
    from outputs import checksum
    path = FIXTURE / info["audio"]
    require(checksum(path) == info["sha256"], "시험 원음의 SHA-256이 다릅니다.")
    return path


def transcribe_case(env, info, lang, model, card):
    from gpu_process import require_idle
    from outputs import checksum
    from score import score
    settings = dict(model=model, language=lang, device=CUDA, align="word", align_device=CUDA)
    if lang == "ko":
        settings.update(speakers="auto", speakers_device=CUDA)
    job = cli("transcribe", {"input": str(fixture_path(info)), "settings": settings}, env)
    folder = Path(env["LOCAL_TRANSCRIBE_RUNS"]) / job["job_id"]
    require_idle(folder)
    result = job_result(job)
    stages = ["transcribe", "align", "speakers"] if lang == "ko" else ["transcribe", "align"]
    for stage in stages:
        check_execution(result["stage_execution"][stage], stage, card, model)
    require(result["applied_language"] == lang and result["alignment_language"] == lang,
            "요청한 전사·정렬 언어와 다릅니다.")
    units = [unit for s in result["segments"] for unit in s["units"]]
    timed = [u for u in units if u["start_ms"] is not None and u["end_ms"] is not None]
    require(timed and all(0 <= u["start_ms"] <= u["end_ms"] <= result["duration_ms"] for u in timed),
            "원음 시간 범위 안의 정렬 결과를 확인하세요.")
    summary = dict(job_id=job["job_id"], revision_id=job["revision_id"], model=model, language=lang,
                   result_sha256=job["result_sha256"], timed_units=len(timed),
                   cer=score(info["reference"], " ".join(s["text"] for s in result["segments"])))
    if lang == "ko":
        turns = result["speaker_turns"]
        require(turns, "화자 구간이 비어 있습니다.")
        summary["speakers"] = len({t["speaker"] for t in turns})
        request = dict(job_id=job["job_id"], expected_revision_id=job["revision_id"],
                       candidate_id=str(uuid4()), start_ms=18250, end_ms=27100, model=model, device=CUDA)
        candidate = cli("retry-segment", request, env)["candidate"]
        check_execution(candidate["execution"], "retry", card, model)
        require(candidate["raw_segments"] and candidate["compute_type"] == "float16",
                "부분 전사 결과 또는 후보 정밀도를 확인하세요.")
        require_idle(folder)
        state = cli("status", {"job_id": job["job_id"]}, env)
        require((state["revision_id"], state["result_sha256"]) == (job["revision_id"], job["result_sha256"])
                and checksum(job["files"]["json"]) == job["result_sha256"], "후보 생성 뒤 기준 판이 다릅니다.")
        summary["candidate_id"] = candidate["candidate_id"]
    return summary


def recovery_case(env, info):
    from outputs import checksum
    from gpu_process import require_idle
    absent = Path(env["LOCAL_TRANSCRIBE_RUNS"]) / "missing-cuda-environment"
    require(not absent.exists(), "누락 환경 시험 대상이 이미 존재합니다.")
    isolated = env | {"LOCAL_TRANSCRIBE_CUDA_ENV": str(absent)}
    request = dict(input=str(fixture_path(info)), settings=dict(language="en", device="cpu",
                   align="word", align_device=CUDA))
    partial = cli("transcribe", request, isolated, expected="partial")
    checkpoint = partial["checkpoints"]["transcribe"]
    require(partial["optional_stages"]["align"]["status"] == "failed"
            and "align" not in partial["checkpoints"]
            and partial["error"]["code"] == "GPU_COMPONENT_MISSING",
            "누락한 CUDA 정렬이 적절한 실패로 남아야 합니다.")
    state = cli("retry-cpu", {"job_id": partial["job_id"], "stage": "align"}, isolated)
    result = job_result(state)
    fallback = result["stage_execution"]["align"]
    require(fallback["actual_device"] == "cpu" and fallback["cpu_fallback"] is True
            and fallback["requested_device"] == CUDA, "복구 장치 기록을 확인하세요.")
    require(state["job_id"] == partial["job_id"] and state["checkpoints"]["transcribe"] == checkpoint
            and checksum(checkpoint["json"]) == checkpoint["sha256"], "기존 전사 체크포인트가 바뀌었습니다.")
    require_idle(Path(env["LOCAL_TRANSCRIBE_RUNS"]) / state["job_id"])
    return dict(job_id=state["job_id"], original_revision=checkpoint["revision_id"],
                recovered_revision=state["revision_id"], failed_stage="align", actual_device="cpu")


def main():
    sys.path.insert(0, str(APP))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, help="아직 존재하지 않는 시험 작업 폴더")
    parser.add_argument("--pci", help="CUDA 장치를 지정하는 PCI 주소")
    parser.add_argument("--case", choices=("hardware", "recovery"), default="hardware",
                        help="hardware는 실물 GPU, recovery는 CUDA 부품 누락과 CPU 복구 시험")
    args = parser.parse_args()
    args.runs.mkdir(parents=True, exist_ok=False)
    env = os.environ | {"LOCAL_TRANSCRIBE_RUNS": str(args.runs.resolve()), "HF_HUB_OFFLINE": "1",
                        "TRANSFORMERS_OFFLINE": "1", "PYANNOTE_METRICS_ENABLED": "0"}
    refs = json.loads((FIXTURE / "시험 음성 기준.json").read_bytes())
    evidence = dict(case=args.case, completed=False, runs=[])
    try:
        if args.case == "hardware":
            for model in ("turbo", "large-v3"):
                request = dict(test=True, backend=CUDA, model=model)
                if args.pci:
                    request["pci"] = args.pci
                diagnostic = cli("devices", request, env)["devices"][CUDA]
                evidence.setdefault("diagnostics", {})[model] = diagnostic
                card = verified_card(diagnostic, model, args.pci)
                cases = [("ko", "dialogue")]
                if model == "turbo":
                    cases += [("en", "en_us"), ("ja", "ja_jp")]
                for lang, key in cases:
                    evidence["runs"].append(transcribe_case(env, refs[key], lang, model, card))
        evidence["explicit_cpu_recovery"] = recovery_case(env, refs["en_us"])
        evidence["completed"] = True
    finally:
        path = args.runs / "cuda-verification.json"
        path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        print(path)


if __name__ == "__main__":
    main()
