"""Provision pinned local transcription dependencies, without installing the product."""
import argparse
import base64
import getpass
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request
import zipfile

PRODUCT = Path(__file__).resolve().parents[1]
APP = PRODUCT / "프로그램"
BASE = PRODUCT / "검증"
SPEC = PRODUCT.parent / "개발 자료/3. 기술 및 부품 명세"
PY = BASE / ".venv/Scripts/python.exe"


def load(path):
    return json.loads(path.read_bytes())


def verified(path, entry):
    if not path.is_file() or path.stat().st_size != entry["size"]:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == entry["sha256"]


def place(path, entry, writer):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        part = Path(temp.name)
    try:
        writer(part)
        if not verified(part, entry):
            raise ValueError(f"바이트 수 또는 SHA-256 불일치: {path.name}. 고정판 또는 원본 백업을 확인하세요.")
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


class SecureRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, url):
        if urlsplit(url).scheme != "https":
            raise ValueError("HTTPS로만 받을 수 있습니다.")
        target = super().redirect_request(req, fp, code, msg, headers, url)
        if target and urlsplit(req.full_url).netloc != urlsplit(url).netloc:
            target.remove_header("Authorization")
        return target


def download(url, path, token=None):
    request = Request(url, headers={"User-Agent": "local-transcription-setup/1"})
    if token and urlsplit(url).hostname == "huggingface.co":
        request.add_unredirected_header("Authorization", "Bearer " + token)
    try:
        with build_opener(SecureRedirect()).open(request, timeout=90) as src, path.open("wb") as dst:
            shutil.copyfileobj(src, dst, 1024 * 1024)
    except HTTPError as error:
        hint = "제공처에서 계정 승인·약관 동의 후 다시 시도하세요." if error.code in (401, 403) else "공급처 고정판 또는 로컬 백업을 확인하세요."
        raise ValueError(f"{urlsplit(url).hostname} HTTP {error.code}. {hint}") from None
    except URLError:
        raise ValueError(f"{urlsplit(url).hostname}에 연결하지 못했습니다. 네트워크 또는 --seed를 확인하세요.") from None


def assemble(source, recipe, level, target):
    # Take upstream program/weight bytes from the verified archive, never execute its build code.
    opener = zipfile.ZipFile if source.suffix == ".zip" else tarfile.open
    with opener(source) as archive, zipfile.ZipFile(target, "w") as wheel:
        for row in load(SPEC / recipe):
            if "member" in row:
                if isinstance(archive, zipfile.ZipFile):
                    data = archive.read(row["member"])
                else:
                    with archive.extractfile(row["member"]) as member:
                        data = member.read()
                if row["eol"]:
                    data = data.replace(b"\r\n", b"\n")
                    if row["eol"] == 2:
                        data = data.replace(b"\n", b"\r\n")
            else:
                data = base64.b64decode(row["metadata_b64"], validate=True)
            item = zipfile.ZipInfo(row["name"], tuple(row["date"]))
            item.create_system = row["system"]
            item.create_version = row["create"]
            item.extract_version = row["extract"]
            item.external_attr = row["external"]
            item.internal_attr = row["internal"]
            wheel.writestr(item, data, compress_type=row["compression"], compresslevel=level)


def prepare(args, assets, groups, archives, wheels):
    counts = {"existing": 0, "seed": 0, "acquired": 0}
    token = None
    cache = BASE / "공급 원본"
    checked = {}

    def source(entry):
        key = entry["sha256"]
        if key in checked:
            return checked[key]
        target = cache / entry["name"]
        if not target.resolve().is_relative_to(BASE.resolve()):
            raise ValueError("공급 원본 경로를 확인하세요.")
        if not verified(target, entry):
            local = args.seed / "공급 원본" / entry["name"] if args.seed else None
            if local and verified(local, entry):
                place(target, entry, lambda p: shutil.copyfile(local, p))
            elif args.offline:
                raise ValueError(f"오프라인 원본 없음: {entry['name']}")
            else:
                place(target, entry, lambda p: download(entry["url"], p))
        checked[key] = target
        return target

    for entry in [*assets, *wheels]:
        rel = entry["path"]
        dest = BASE / rel
        if not dest.resolve().is_relative_to(BASE.resolve()):
            raise ValueError("공유 부품 경로가 저장소 밖을 가리킵니다: " + rel)
        if verified(dest, entry):
            counts["existing"] += 1
            continue
        local = args.seed / rel if args.seed else None
        gated = groups.get(entry.get("group"), {}).get("auth", False)
        if local and not verified(local, entry):
            local = None
        if gated and args.community and not local:
            candidate = args.community / rel.split("pyannote-speaker-diarization-community-1/")[1]
            if verified(candidate, entry):
                local = candidate
        if local:
            writer = lambda p: shutil.copyfile(local, p)
            counts["seed"] += 1
        elif "template" in entry:
            writer = lambda p: shutil.copyfile(SPEC / "배치 명세" / entry["template"], p)
        elif "archive" in entry:
            archive = source(archives[entry["archive"]])
            def writer(p):
                with zipfile.ZipFile(archive) as z, z.open(entry["member"]) as src, p.open("wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
        elif "source" in entry:
            build = entry["source"]
            archive = source(build)
            writer = lambda p: assemble(archive, build["recipe"], build["level"], p)
        elif args.offline:
            raise ValueError(f"로컬 공급본 누락: {rel}. 같은 상대 위치에 검증된 파일을 준비하세요.")
        else:
            if gated and token is None:
                if not args.hf_login:
                    raise ValueError("Community-1 공식 약관 동의와 접근 승인이 필요합니다. --community 폴더 또는 --hf-login을 사용하세요.")
                token = getpass.getpass("승인된 Hugging Face 읽기 토큰 (저장하지 않음): ")
            writer = lambda p: download(entry["url"], p, token if gated else None)
        print("배치:", rel, flush=True)
        place(dest, entry, writer)
        if not (local and local.is_file()):
            counts["acquired"] += 1
    print(json.dumps(counts))


def environment_ok():
    if not PY.is_file():
        return False
    probe = ("import pathlib,sys; assert sys.version_info[:3]==(3,13,13); "
             "assert pathlib.Path(sys.prefix).resolve()==pathlib.Path(sys.argv[1]).resolve()")
    return subprocess.run([PY, "-I", "-B", "-c", probe, PY.parents[1]], capture_output=True).returncode == 0


def installation(assets):
    if not environment_ok():
        raise ValueError("현재 위치의 Python 3.13.13 가상환경이 준비되지 않았습니다. install을 실행하세요.")
    check = Path(__file__).with_name("installed.py")
    subprocess.run([PY, "-I", "-B", check], check=True)
    for entry in assets:
        if not verified(BASE / entry["path"], entry):
            raise ValueError("누락·손상: " + entry["path"])
    process = subprocess.run([PY, "-B", "-X", "utf8", APP / "cli.py", "doctor", "-"], cwd=APP,
                             input=b"{}", capture_output=True,
                             env=os.environ | {"LOCAL_TRANSCRIBE_COMPONENTS": str(BASE), "PYTHONDONTWRITEBYTECODE":"1"})
    if process.returncode or not json.loads(process.stdout).get("ready"):
        raise ValueError("실행 진단 실패. cli.py doctor에서 모델·도구·CPU int8 지원을 확인하세요.")
    print(f"무결성 및 실행 준비 확인: 자산 {len(assets)}개, 고정 패키지 107종.")


def install(wheels):
    if not environment_ok():
        subprocess.run([sys.executable, "-m", "venv", PY.parents[1]], check=True)
    for entry in wheels:
        if not verified(BASE / entry["path"], entry):
            raise ValueError("wheel 준비 필요: " + entry["file"])
    subprocess.run([PY, "-I", "-m", "pip", "--isolated", "install", "--disable-pip-version-check",
                    "--no-index", "--no-compile", "--require-hashes", "--find-links", BASE / "wheels",
                    "-r", APP / "windows-cpu.lock"], check=True)
    subprocess.run([PY, "-I", "-m", "pip", "check"], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from profile_install import PROFILES
    parser.add_argument("action", choices=["plan", "status", "smoke", "prepare", "install", "check", "all"])
    parser.add_argument("--profile", choices=PROFILES, help="기본 cpu, status는 생략 시 네 환경 조회")
    parser.add_argument("--source", type=Path, action="append", help="고정 공급 파일 또는 기존 부품 폴더. GPU는 반복 가능")
    parser.add_argument("--target", type=Path, help="선택 GPU 환경 경로. 설치는 새 경로 또는 정상 환경만 허용")
    parser.add_argument("--python312", type=Path, help="amd-stages용 기존 CPython 3.12.10 x64")
    parser.add_argument("--runs", type=Path, help="status에서 이전 모델별 정밀 진단 증거를 읽을 작업 폴더")
    parser.add_argument("--deep", action="store_true", help="status/plan에서 설치 파일 RECORD와 pip 의존성 검사")
    parser.add_argument("--seed", type=Path, help="부품 장부 상대경로와 wheels를 담은 개인 보관 폴더")
    parser.add_argument("--community", type=Path, help="승인 받아 받은 Community-1 루트")
    parser.add_argument("--offline", action="store_true", help="온라인 취득 차단")
    parser.add_argument("--hf-login", action="store_true", help="제공자 접근 승인 후 읽기 토큰을 대화식 입력")
    parser.add_argument("--archives", action="store_true", help="실행에 쓰지 않는 과거 VAD 자료도 검사/확보")
    parser.add_argument("--pci", help="amd-asr 또는 nvidia-cuda smoke의 PCI 주소")
    args = parser.parse_args()
    from profiles import run
    if run(args):
        return
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64","x86_64") or sys.maxsize < 2**32 or sys.version_info[:3] != (3, 13, 13):
        raise ValueError("공식 CPython 3.13.13 Windows x64 (Tcl/Tk, pip, venv 포함)가 필요합니다.")
    manifest = load(SPEC / "assets.json")
    groups = manifest["groups"]
    assets = [row for row in manifest["files"] if args.archives or groups[row["group"]]["required"]]
    wheels = load(SPEC / "wheels.json")
    if args.action == "all" and environment_ok():
        try:
            installation(assets)
            return
        except (ValueError, subprocess.CalledProcessError):
            pass
    if args.action in ("prepare", "all"):
        prepare(args, assets, groups, manifest["archives"], wheels)
    if args.action in ("install", "all"):
        install(wheels)
    if args.action in ("install", "all", "check"):
        installation(assets)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError, zipfile.BadZipFile) as exc:
        print("구성 중단:", exc, file=sys.stderr)
        sys.exit(2)
