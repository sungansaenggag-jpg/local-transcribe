"""Create a new optional Windows GPU environment from verified local archives."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

SPEC = Path(__file__).resolve().parents[2] / "개발 자료/3. 기술 및 부품 명세"


def read(name):
    return json.loads((SPEC / name).read_bytes())


def inventory(mode):
    cpu = read("wheels.json")
    stages = read("windows-amd-stages.json")["packages"]
    if mode == "stages":
        rows, python = stages, (3, 12, 10)
    else:
        overlay = read("windows-nvidia-cuda.json" if mode == "cuda" else "windows-amd-asr.json")
        rows = [row for row in cpu if row["name"] not in overlay["exclude"]]
        rows += [row for row in overlay["components"] if row["file"].endswith(".whl")]
        python = (3, 13, 13)
    # Older CPU wheelhouses use normalized py3 filenames for six py2.py3 wheels.
    aliases = {}
    for row in cpu + stages:
        aliases.setdefault(row["sha256"], set()).add(row["file"])
    return [row | {"file_aliases": sorted(aliases.get(row["sha256"], set()) - {row["file"]})}
            for row in rows], python


def find(row, folders):
    for directory in folders:
        for name in (row["file"], *row.get("file_aliases", [])):
            file = directory / name
            if file.is_file() and file.stat().st_size == row["size"]:
                with file.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() == row["sha256"]:
                        return file.resolve()
    raise ValueError("파일 누락 또는 SHA-256 불일치: " + row["file"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["asr", "stages", "cuda"])
    parser.add_argument("--archives", type=Path, action="append", required=True)
    parser.add_argument("--target", type=Path)
    args = parser.parse_args()
    rows, python = inventory(args.mode)
    files = [find(row, args.archives) for row in rows]
    print(f"무결성 확인: {len(files)}개 파일", flush=True)
    if args.target is None:
        return
    if sys.platform != "win32" or sys.maxsize <= 2**32 or sys.version_info[:3] != python:
        raise ValueError(f"이 모드에는 Windows x64 Python {'.'.join(map(str,python))}가 필요합니다.")
    args.target.mkdir(parents=True, exist_ok=False)
    subprocess.run([sys.executable, "-I", "-m", "venv", str(args.target)], check=True)
    cmd = [str(args.target / "Scripts/python.exe"), "-I", "-B", "-m", "pip", "--isolated"]
    install = [*cmd, "install", "--no-index", "--disable-pip-version-check", "--no-deps", "--no-build-isolation", "--no-compile"]
    if args.mode == "stages":
        # ROCm's small source distribution uses setuptools as its build backend.
        setuptools = next(file for file in files if file.name.startswith("setuptools-"))
        subprocess.run([*install, str(setuptools)], check=True)
    subprocess.run([*install, *map(str, files)], check=True)
    subprocess.run([*cmd, "check"], check=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        raise SystemExit(str(exc))
