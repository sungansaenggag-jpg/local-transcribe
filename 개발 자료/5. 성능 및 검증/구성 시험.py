"""Run one public reference recording through the configured program. The new job stays local."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys

here = Path(__file__).resolve().parent
product = here.parents[1] / "완성품"
app = product / "프로그램"
python = product / "검증/.venv/Scripts/python.exe"
source = here / "시험 자료/02-한국어-두화자.wav"
reference = json.loads((here / "시험 자료/시험 음성 기준.json").read_bytes())["dialogue"]
if hashlib.sha256(source.read_bytes()).hexdigest() != reference["sha256"]:
    sys.exit("시험 입력 해시가 일치하지 않습니다.")
env = os.environ | {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
                    "HF_HUB_DISABLE_TELEMETRY": "1", "PYANNOTE_METRICS_ENABLED": "0"}
def run(command, args):
    p = subprocess.run([python, "-B", "-X", "utf8", app / "cli.py", command, "-"], cwd=app,
                       env=env, input=json.dumps(args).encode(), capture_output=True)
    if not p.stdout:
        sys.exit(f"{command}에서 응답이 없습니다. 종료 코드 {p.returncode}")
    response = json.loads(p.stdout)
    if p.returncode or response.get("status") != "completed":
        sys.exit(f"{command} 실패: {response.get('error')}")
    return response

if not run("doctor", {}).get("ready"):
    sys.exit("환경 진단을 확인하세요.")
job = run("transcribe", {"input": str(source), "settings": {
    "model": "turbo", "language": "ko", "align": "word", "speakers": 2, "export": ["md", "txt", "srt"]}})
files = job["files"]
if set(files) != {"json", "md", "txt", "srt"} or not all(Path(p).stat().st_size for p in files.values()):
    sys.exit("예상 결과 파일이 없습니다.")
result = json.loads(Path(files["json"]).read_bytes())
counts = {"segments": len(result["segments"]), "alignment_units": sum(len(s["units"]) for s in result["segments"]),
          "speaker_turns": len(result["speaker_turns"])}
if not all(counts.values()) or any(job["optional_stages"][name]["status"] != "completed" for name in ("align", "speakers")):
    sys.exit("전사·정렬·화자 단계 결과를 확인하세요.")
print(json.dumps({"job_id": job["job_id"], "seconds": job["processing_seconds"], **counts}, indent=2))
