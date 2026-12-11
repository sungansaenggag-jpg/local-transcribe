"""Versioned local presets; input paths and stream indices belong to individual jobs."""
import json

from locking import locked
from outputs import json_bytes, publish
from runtime import RUNS, PINS, Problem, resolve

STORE = RUNS / "presets.json"
KEYS = ("model","language","align","speakers","export")
DEVICE_KEYS = ("device","align_device","speakers_device")


def records():
    return json.loads(STORE.read_bytes()) if STORE.is_file() else []


def select(ref):
    if not isinstance(ref,dict) or set(ref)!={"name","version"} or type(ref["version"]) is not int:
        raise Problem("INVALID_INPUT","프리셋 이름과 정수 판 번호가 필요합니다.")
    for item in records():
        if (item["name"],item["version"])==(ref["name"],ref["version"]):
            resolve(item["settings"])
            return item
    raise Problem("INVALID_INPUT","지정한 프리셋 판을 찾을 수 없습니다.")


def save_preset(args):
    name, settings = args.get("name"),args.get("settings")
    if not isinstance(name,str) or not name.strip() or len(name)>80:
        raise Problem("INVALID_INPUT","프리셋 이름은 1~80자입니다.")
    if not isinstance(settings,dict) or set(settings)-set(KEYS+DEVICE_KEYS):
        raise Problem("UNSUPPORTED_OPTION","프리셋에 저장할 설정을 확인하세요.",allowed=list(KEYS+DEVICE_KEYS))
    resolved = resolve(settings)
    name = name.strip()
    STORE.parent.mkdir(parents=True,exist_ok=True)
    with locked(STORE.with_suffix(".lock")):
        items = records()
        version = 1+max((v["version"] for v in items if v["name"]==name),default=0)
        item = dict(name=name,version=version,engine="whisperx",engine_version=PINS["whisperx"],
                    execution_path="batch",settings_schema_version="3",settings={k:resolved[k] for k in (*KEYS, *(k for k in DEVICE_KEYS if k in settings))})
        publish(STORE,json_bytes(items+[item]),replace=True)
    return item
