"""Translate only registered job artifacts between disk records and the local CLI view."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re
import stat
from uuid import UUID

from runtime import Problem


def conflict(reason, message):
    return Problem("REVISION_CONFLICT", message, 5, reason=reason)


def ordinary(path):
    """Do not follow a junction, symlink or shared file when accessing a job."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if (info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (stat.S_ISREG(info.st_mode) and info.st_nlink > 1)):
        raise conflict("outside_job", "작업 파일 또는 폴더가 다른 위치와 연결되어 있습니다.")


def job_entry(path):
    ordinary(path.parent.parent)
    ordinary(path.parent)
    ordinary(path)
    return path


def identifier(value):
    try:
        if str(UUID(value)) == value:
            return value
    except (ValueError, TypeError, AttributeError):
        pass
    raise conflict("identity", "작업 파일의 식별자가 올바르지 않습니다.")


def verified(path, digest):
    from outputs import checksum
    path = job_entry(Path(path))
    if not path.is_file():
        raise conflict("missing", "등록된 작업 파일을 찾을 수 없습니다.")
    if checksum(path) != digest:
        raise conflict("damaged", "등록된 작업 파일의 SHA-256이 다릅니다.")
    return path


def paths(folder, state, *, to_disk=False):
    """Old absolute references are parsed as names. Their original location is never opened."""
    ordinary(folder.parent)
    ordinary(folder)
    record = deepcopy(state)
    if record.get("job_id") is not None and record["job_id"] != folder.name:
        raise conflict("identity", "작업 번호와 저장 폴더가 다릅니다.")
    if record.get("artifact_path_base") not in (None, "job"):
        raise conflict("identity", "알 수 없는 작업 파일 경로 형식입니다.")
    if "attempt_id" in record:
        identifier(record["attempt_id"])
    origins = set()
    def bind(value, expected):
        if not isinstance(value, str) or not value or ".." in re.split(r"[\\/]", value):
            raise conflict("outside_job", "작업 폴더 밖의 경로를 사용할 수 없습니다.")
        ref = PureWindowsPath(value)
        if ref.name != expected or not expected or any(c in expected for c in '/\\:'):
            raise conflict("identity", "작업 파일명과 등록된 식별자가 다릅니다.")
        if ref.is_absolute():
            if (ref.parent != folder and (ref.parent.name != folder.name or ref.parent.parent.name.lower() != "runs")
                    or ref.drive.startswith(("\\\\?","\\\\."))):
                raise conflict("outside_job", "다른 폴더의 작업 파일을 참조합니다.")
            if not to_disk and record.get("artifact_path_base") == "job":
                raise conflict("outside_job", "작업 기준 경로에 절대경로가 있습니다.")
            origins.add(ref.parent)
        elif value != expected:
            raise conflict("outside_job", "작업 폴더의 직접 하위 파일만 사용할 수 있습니다.")
        target = folder / expected
        ordinary(target)
        return expected if to_disk else str(target)

    digests = {}
    def register(rev, digest):
        identifier(rev)
        if rev in digests and digests[rev] != digest:
            raise conflict("ambiguous", "같은 결과판에 서로 다른 SHA-256이 등록되어 있습니다.")
        digests[rev] = digest

    def exports(files, rev):
        for fmt in files:
            if fmt not in ("json", "md", "txt", "srt"):
                raise conflict("identity", "지원하지 않는 작업 출력 형식입니다.")
            files[fmt] = bind(files[fmt], f"{rev}.{fmt}")

    if record.get("files") and not record.get("revision_id"):
        raise conflict("identity", "출력 파일에 대응하는 결과판이 없습니다.")
    if record.get("revision_id"):
        rev = record["revision_id"]
        register(rev, record["result_sha256"])
        if "json" not in record.get("files", {}):
            raise conflict("missing", "기준 결과 JSON의 참조가 없습니다.")
        exports(record["files"], rev)
    for item in record.get("checkpoints", {}).values():
        rev = item["revision_id"]
        register(rev, item["sha256"])
        item["json"] = bind(item["json"], f"{rev}.json")
        exports(item.get("files", {}), rev)
    pcm = record.get("decoded")
    if pcm:
        name = PureWindowsPath(pcm["path"]).name
        match = re.fullmatch(r"audio-([0-9a-f-]{36})\.wav", name)
        if not match:
            raise conflict("identity", "변환 음원 식별자를 확인하세요.")
        identifier(match[1])
        pcm["path"] = bind(pcm["path"], name)
    for cid, item in record.get("candidates", {}).items():
        name = PureWindowsPath(item["path"]).name
        match = re.fullmatch(r"candidate-"+identifier(cid)+r"-([0-9a-f-]{36})\.json", name)
        if not match:
            raise conflict("identity", "후보 번호와 파일명이 다릅니다.")
        identifier(match[1])
        item["path"] = bind(item["path"], name)
    if len(origins) > 1:
        raise conflict("ambiguous", "하나의 작업에 서로 다른 저장 위치가 등록되어 있습니다.")
    if to_disk:
        record["artifact_path_base"] = "job"
    return record


def read_record(folder):
    manifest = job_entry(folder / "job.json")
    return paths(folder, json.loads(manifest.read_bytes()))


def verified_json(path, digest, **identity):
    path = job_entry(Path(path))
    try:
        content = path.read_bytes()
    except FileNotFoundError as exc:
        raise conflict("missing", "등록된 작업 파일을 찾을 수 없습니다.") from exc
    if hashlib.sha256(content).hexdigest() != digest:
        raise conflict("damaged", "등록된 작업 파일의 SHA-256이 다릅니다.")
    data = json.loads(content)
    if any(data.get(key) != value for key, value in identity.items()):
        raise conflict("identity", "파일 내용의 작업·판·후보 번호가 등록값과 다릅니다.")
    return data
