"""Recover the pinned Windows wheels from this installation's pip download cache."""
from email.parser import BytesParser
import hashlib
import ensurepip
import os
from importlib import metadata
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import BadZipFile, ZipFile

from packaging.tags import parse_tag, sys_tags
from packaging.utils import canonicalize_name

from runtime import APP, BASE


def main():
    output = APP / "checks" / "stage5-install"
    wheels = output / "wheels"
    wheels.mkdir(parents=True, exist_ok=True)
    wanted = {canonicalize_name(d.metadata["Name"]): d.version for d in metadata.distributions()}
    tags = list(sys_tags())
    recovered = {}
    cache = BASE / "설치캐시" / "pip"
    bundled = Path(ensurepip.__file__).parent / "_bundled"
    for file in sorted([*bundled.glob("*.whl"), *cache.rglob("*.whl"), *cache.rglob("*.body")]):
        try:
            with ZipFile(file) as archive:
                entry = next((n for n in archive.namelist() if n.endswith(".dist-info/WHEEL")), None)
                if not entry:
                    continue
                prefix = entry.rsplit("/", 1)[0]
                meta = BytesParser().parsebytes(archive.read(prefix + "/METADATA"))
                name = canonicalize_name(meta["Name"])
                if name in recovered or wanted.get(name) != meta["Version"]:
                    continue
                info = BytesParser().parsebytes(archive.read(entry))
                wheel_tags = set().union(*(parse_tag(t) for t in info.get_all("Tag")))
                tag = next((t for t in tags if t in wheel_tags), None)
                if not tag:
                    continue
                build = info.get("Build")
                stem = prefix.removesuffix(".dist-info")
                dest = wheels / (stem + ("-" + build if build else "") + f"-{tag}.whl")
                shutil.copyfile(file, dest)
                recovered[name] = dest
        except BadZipFile:
            continue
    if "whisperx" not in recovered:
        copy = output / "build-whisperx"
        shutil.copytree(BASE / "검증용 부품/whisperX", copy, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".git", "*.egg-info", "__pycache__", "build"))
        subprocess.run([sys.executable, "-m", "pip", "--cache-dir", str(output / "build-cache"), "wheel", "--no-index", "--no-deps",
                        "--no-build-isolation", "--wheel-dir", str(wheels), str(copy)], check=True,
                       env=os.environ | {"SOURCE_DATE_EPOCH":"946684800", "PYTHONUTF8":"1"})
        recovered["whisperx"] = next(wheels.glob("whisperx-*.whl"))
    missing = sorted(set(wanted) - recovered.keys())
    print("Missing wheels:", missing, flush=True)
    if missing:
        raise SystemExit(1)
    lines = []
    for name, file in sorted(recovered.items()):
        with file.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        lines.append(f"{name}=={wanted[name]} --hash=sha256:{digest}")
    (output / "windows-cpu.lock").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(len(lines), "pinned wheels", output)


if __name__ == "__main__":
    main()
