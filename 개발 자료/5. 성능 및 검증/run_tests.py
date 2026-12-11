"""Run the preserved unit suite against the assembled program in this checkout."""
from pathlib import Path
import hashlib
import shutil
import sys
import unittest

here = Path(__file__).resolve().parent
product = here.parents[1] / "완성품"
sys.path.insert(0, str(product / "프로그램"))
target = product / "검증/시험 음성"
target.mkdir(parents=True, exist_ok=True)
for src in (here / "시험 자료").glob("*"):
    dest = target / src.name
    if dest.exists():
        if hashlib.sha256(src.read_bytes()).digest() != hashlib.sha256(dest.read_bytes()).digest():
            raise SystemExit(f"기존 시험 파일 불일치: {src.name}")
    else:
        shutil.copyfile(src, dest)
suite = unittest.defaultTestLoader.discover(str(here / "시험 코드"))
raise SystemExit(not unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful())
