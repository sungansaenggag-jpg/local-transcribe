"""Copy the optional skill without replacing an existing installation."""
import argparse
import filecmp
import os
from pathlib import Path
import shutil
import sys

product = Path(__file__).resolve().parents[1]
source = product.parent / "개발 자료/8. 에이전트 스킬/local-transcribe"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--skills-dir", type=Path, default=Path.home() / ".agents/skills")
parser.add_argument("--link-user", action="store_true", help="Windows 사용자 환경에 프로그램 경로 저장")
args = parser.parse_args()
target = args.skills_dir / source.name
files = [p for p in source.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
for src in files:
    dst = target / src.relative_to(source)
    if dst.exists() and not filecmp.cmp(src, dst, shallow=False):
        sys.exit("기존 스킬과 내용이 다릅니다. 기존 스킬을 백업하고 별도 위치에서 검증하세요.")
for src in files:
    dst = target / src.relative_to(source)
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        with src.open("rb") as inp, dst.open("xb") as out:
            shutil.copyfileobj(inp, out)
print(target)
if args.link_user:
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
        winreg.SetValueEx(key, "LOCAL_TRANSCRIBE_APP", 0, winreg.REG_SZ, str(product / "프로그램"))
    print("다음 Windows 로그인 후 새 Codex 세션에서 사용할 수 있습니다.")
else:
    print("이 세션의 LOCAL_TRANSCRIBE_APP에 다음 폴더를 연결하세요:", product / "프로그램")
