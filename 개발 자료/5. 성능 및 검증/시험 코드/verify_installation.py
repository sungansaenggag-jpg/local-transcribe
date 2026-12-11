"""Offline integrity check for the installed workbench. Reports all missing or changed files."""
import argparse
import base64
from importlib import metadata
import json
from pathlib import Path
import sys

from outputs import checksum
from runtime import APP, BASE


def verify(base, inventory, packages=False):
    errors = []
    counts = {"assets": 0, "package_files": 0, "distributions": 0}
    def check(path, expected, group):
        counts[group] += 1
        try:
            value = checksum(path)
        except OSError as exc:
            errors.append(dict(file=str(path), problem=type(exc).__name__))
        else:
            if value != expected:
                errors.append(dict(file=str(path), problem="SHA256_MISMATCH"))
    for relative, expected in inventory.items():
        check(base / relative, expected, "assets")
    if packages:
        for line in (APP / "windows-cpu.lock").read_text("utf-8").splitlines():
            name, version = line.split()[0].split("==")
            counts["distributions"] += 1
            try:
                dist = metadata.distribution(name)
            except metadata.PackageNotFoundError:
                errors.append(dict(package=name, problem="PACKAGE_MISSING"))
                continue
            if version != dist.version or not dist.files:
                errors.append(dict(package=name, problem="VERSION_OR_RECORD"))
                continue
            for entry in dist.files:
                digest = entry.hash
                if digest and digest.mode == "sha256":
                    expected = base64.urlsafe_b64decode(digest.value + "==").hex()
                    check(Path(dist.locate_file(entry)), expected, "package_files")
    return dict(ready=not errors, checked=counts, issues=errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--packages", action="store_true", help="also verify installed wheel RECORD hashes")
    result = verify(BASE, json.loads((APP/"asset-sha256.json").read_bytes()), parser.parse_args().packages)
    print(json.dumps(result, ensure_ascii=True, indent=2))
    sys.exit(0 if result["ready"] else 3)
