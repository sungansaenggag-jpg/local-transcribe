"""Plan and acquire only pinned Windows GPU artifacts; all writes stay under the component base."""
import hashlib
from pathlib import Path
import shutil
import tempfile
import zipfile

import configure
from prepare_amd import inventory, read


MODES = {"amd-asr": "asr", "amd-stages": "stages", "nvidia-cuda": "cuda"}
FOLDERS = ("wheels", "gpu-wheels", "cuda-wheels", "공급 원본")
SDK = Path("python") / "3.12.10"


def package_rows(profile):
    shared = {row["sha256"]: row for row in read("wheels.json")}
    rocm = read("windows-amd-asr.json")["components"][0]
    rows = []
    for raw in inventory(MODES[profile])[0]:
        # The same digest has the same build recipe, including Julius on CPython 3.12.
        row = raw | shared.get(raw["sha256"], {})
        row["file_aliases"] = sorted({raw["file"], *raw.get("file_aliases", [])} - {row["file"]})
        row.setdefault("path", "gpu-wheels/" + row["file"])
        if "#" in (row.get("url") or ""):
            url, member = row["url"].split("#", 1)
            if url != rocm["url"]:
                raise ValueError("공급 압축 파일이 장부와 다릅니다.")
            row["source"] = rocm | {"name": rocm["file"], "member": member}
        rows.append(row)
    return rows


def python_row():
    row = read("windows-amd-stages.json")["python"]
    return row | {"path": "공급 원본/" + row["file"], "role": "정렬·화자 전용 CPython 3.12.10 x64"}


def folders(base, sources):
    # Accept individual archive directories and configured component roots without scanning personal files.
    return list(dict.fromkeys(p.resolve() for root in (base, *sources)
                              for p in (Path(root), *(Path(root) / name for name in FOLDERS))))


def locate(row, candidates, checked):
    for file in dict.fromkeys(candidates):
        key = (file, row["sha256"])
        if key not in checked:
            checked[key] = configure.verified(file, row)
        if checked[key]:
            return file
    return None


def managed(base, rel):
    dest = base / rel
    if not dest.resolve().is_relative_to(base.resolve()):
        raise ValueError("부품 저장 경로가 지정한 루트 밖을 가리킵니다: " + str(rel))
    return dest


def inspect(base, dirs, row, checked):
    target = managed(base, row["path"])
    names = (row["file"], *row.get("file_aliases", []))
    local = locate(row, [target, *(d / name for name in names for d in dirs)], checked)
    source = row.get("source")
    upstream = (source | {"file": source["name"], "path": "공급 원본/" + source["name"]}) if source else row
    source_file = local if not source else None
    if source and not local:
        source_file = locate(upstream, [managed(base, upstream["path"]), *(d / upstream["file"] for d in dirs)], checked)
    if not local and not source_file and not (upstream.get("url") or "").startswith("https://"):
        raise ValueError("고정 공급 URL 또는 검증된 원본 파일 필요: " + row["file"])
    return target, local, upstream, source_file


def plan(profile, base, sources=(), *, include_python=True):
    base = Path(base).resolve()
    dirs = folders(base, sources)
    rows = package_rows(profile)
    package_bytes = sum(r["size"] for r in rows)
    if profile == "amd-stages" and include_python:
        rows.append(python_row())
    checked, downloads, writes, files = {}, {}, {}, []
    for row in rows:
        target, local, upstream, source_file = inspect(base, dirs, row, checked)
        if not local or (target.exists() and local != target):
            writes[row["sha256"]] = row["size"]
        needed = not local and not source_file
        if needed:
            downloads[upstream["sha256"]] = dict(file=upstream["file"], sha256=upstream["sha256"],
                                                  size=upstream["size"], url=upstream["url"])
            writes[upstream["sha256"]] = upstream["size"]
        files.append(dict(file=row["file"], version=row.get("version"), size=row["size"], sha256=row["sha256"],
                          path=row["path"], role=row.get("role") or row.get("name") or row["file"],
                          license=row.get("license") or row.get("metadata_license"), notices=row.get("notices", []),
                          url=upstream["url"], upstream_sha256=upstream["sha256"],
                          state="in_place" if local == target else "reusable" if local else
                                "build_from_verified_archive" if source_file else "download_required",
                          repair=target.exists() and local != target,
                          available_path=str(local or source_file) if local or source_file else None))
    return dict(profile=profile, package_bytes=package_bytes, missing_download_bytes=sum(r["size"] for r in downloads.values()),
                cache_write_bytes=sum(writes.values()), downloads=list(downloads.values()), files=files)


def obtain(base, dirs, row, offline, checked):
    target, local, upstream, source_file = inspect(base, dirs, row, checked)
    if local:
        if not target.exists() or local == target:
            return local
        configure.place(target, row, lambda path: shutil.copyfile(local, path))
        return target
    if not source_file:
        if offline:
            raise ValueError("오프라인 공급본 누락·손상: " + upstream["file"])
        source_file = managed(base, upstream["path"])
        configure.place(source_file, upstream, lambda path: configure.download(upstream["url"], path))
    if "source" not in row:
        return source_file
    source = row["source"]
    def materialize(part):
        if "member" in source:
            with zipfile.ZipFile(source_file) as archive, archive.open(source["member"]) as src, part.open("wb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
        else:
            configure.assemble(source_file, source["recipe"], source["level"], part)
    configure.place(target, row, materialize)
    return target


def prepare(profile, base, sources=(), offline=False):
    base = Path(base).resolve()
    dirs = folders(base, sources)
    checked = {}
    return list(dict.fromkeys(obtain(base, dirs, row, offline, checked).parent for row in package_rows(profile)))


def stage_python(base, sources=(), offline=False):
    """Keep the verified NuGet base interpreter local; existing venvs keep their original base paths."""
    base = Path(base).resolve()
    package = obtain(base, folders(base, sources), python_row(), offline, {})
    destination = managed(base, SDK)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(package) as archive:
        members = [m for m in archive.infolist() if not m.is_dir() and m.filename.startswith("tools/")]
        def matches(folder):
            if not folder.is_dir():
                return False
            allowed = {Path(m.filename) for m in members}
            for item in folder.rglob("*"):
                rel = item.relative_to(folder)
                if item.is_symlink() or item.is_junction():
                    return False
                if item.is_file() and rel not in allowed and not (item.suffix == ".pyc" and "__pycache__" in rel.parts):
                    return False
            for member in members:
                file = managed(folder, member.filename)
                if not file.is_file() or file.stat().st_size != member.file_size:
                    return False
                with archive.open(member) as src, file.open("rb") as dst:
                    if hashlib.file_digest(src, "sha256").digest() != hashlib.file_digest(dst, "sha256").digest():
                        return False
            return True
        index = 0
        while destination.exists():
            if matches(destination):
                return destination / "tools/python.exe"
            index += 1
            # Retain the damaged base and any environments that reference it.
            destination = managed(base, SDK.with_name(f"3.12.10-recovery-{index}"))
        with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
            staged = Path(tmp) / "python"
            for member in members:
                file = managed(staged, member.filename)
                file.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as src, file.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
            if not (staged / "tools/python.exe").is_file():
                raise ValueError("검증된 Windows NuGet Python 실행 파일이 없습니다.")
            try:
                staged.rename(destination)
            except FileExistsError:
                if not matches(destination):
                    raise
    return destination / "tools/python.exe"
