"""Exercise idempotency while running, real CLI errors, and on-disk export conflicts."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from uuid import uuid4

from runtime import APP, BASE, RUNS
from verify_stage1 import invoke


def main():
    key = str(uuid4())
    out = APP / "checks" / key
    files = []
    for directory, original in [("통화 하나", "04-무음.wav"), ("통화 둘", "06-한국어-숫자와고유명사.wav")]:
        path = out / directory / "같은 이름.wav"
        path.parent.mkdir(parents=True)
        shutil.copyfile(BASE / "시험 음성" / original, path)
        files.append(path)
    request = dict(input=str(files[0]), job_id=key)
    dry = invoke("transcribe", request | {"validate_only": True})
    assert dry["effective_settings"]["model"] == "turbo" and not (RUNS / key).exists()
    for settings in ({"batch_size": 2}, {"imaginary": 4}):
        error = invoke("transcribe", request | {"settings": settings}, 2)["error"]
        assert error["field"] in settings and "allowed" in error
    assert invoke("capabilities", {"model": "large-v3"})["models"]["large-v3"]["ready"]

    with subprocess.Popen([sys.executable, str(APP/"cli.py"), "transcribe", "-"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        proc.stdin.write(json.dumps(request).encode())
        proc.stdin.close()
        deadline = time.monotonic() + 60
        while not (RUNS / key / "job.json").is_file() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert invoke("status", {"job_id": key})["status"] == "running"
        assert invoke("transcribe", request)["status"] == "running"
        assert invoke("transcribe", request | {"settings": {"model": "large-v3"}}, 5)["error"]["code"] == "REQUEST_CONFLICT"
        proc.wait(timeout=120)
        assert proc.returncode == 0, proc.stderr.read()
        silence = json.loads(proc.stdout.read())
    assert silence["notice"] == "NO_SPEECH" and set(silence["files"]) == {"json"}
    assert json.loads(Path(silence["files"]["json"]).read_bytes())["segments"] == []
    assert invoke("transcribe", request)["revision_id"] == silence["revision_id"]

    speech = invoke("transcribe", {"input": str(files[1]), "settings": {"export": []}})
    assert speech["job_id"] != key and set(speech["files"]) == {"json"}
    export = dict(job_id=speech["job_id"], revision_id=speech["revision_id"], formats=["md"])
    first = invoke("export", export)
    assert invoke("export", export)["files"] == first["files"]
    md = Path(first["files"]["md"])
    md.write_bytes(b"external edit")
    assert invoke("export", export, 5)["error"]["code"] == "REVISION_CONFLICT"
    assert md.read_bytes() == b"external edit"
    assert invoke("export", export | {"revision_id": str(uuid4())}, 5)["error"]["code"] == "REVISION_CONFLICT"
    assert Path(silence["files"]["json"]).is_file()
    print("PASS: status, live duplicate, conflicting request, completed replay, no speech, same filename, export conflict")


if __name__ == "__main__":
    main()
