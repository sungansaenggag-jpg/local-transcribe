"""Read-only plans and opt-in GPU provisioning. CPU installation retains its original entry point."""
import json
from pathlib import Path
import sys

import configure as cpu
from hardware_status import evidence, status as hardware
from profile_install import PROFILES, check_python, free_bytes, inspect_env, install_gpu, target_for


def shared_assets(base, manifest, include_archives=False):
    files = [f for f in manifest["files"] if include_archives or manifest["groups"][f["group"]]["required"]]
    missing = [f["path"] for f in files if not (base/f["path"]).is_file() or (base/f["path"]).stat().st_size != f["size"]]
    return files, dict(files=len(files), bytes=sum(f["size"] for f in files),
                       missing_or_wrong_size=missing, verification="presence_and_size")


def cpu_plan(base, manifest, files, seed, community):
    missing, additions, pinned = {}, 0, []
    for row in [*files, *cpu.load(cpu.SPEC/"wheels.json")]:
        path = row["path"]
        dest = base/path
        if cpu.verified(dest, row):
            continue
        additions += row["size"]
        origin = row.get("source") or manifest["archives"].get(row.get("archive")) or row
        item = dict(path=path, sha256=row["sha256"], size=row["size"])
        local = seed/path if seed else None
        if community and manifest["groups"].get(row.get("group"), {}).get("auth") and not (local and cpu.verified(local,row)):
            local = community/path.split("pyannote-speaker-diarization-community-1/")[1]
        if local and cpu.verified(local, row):
            item["state"] = "seed"
        elif "template" in row:
            item["state"] = "repo_template"
        elif origin is not row and any(cpu.verified(p/"공급 원본"/origin["name"], origin) for p in (base, seed) if p):
            item["state"] = "cached_upstream"
        else:
            item["state"] = "download_required"
            missing[origin["sha256"]] = dict(url=origin["url"], size=origin["size"], sha256=origin["sha256"])
        pinned.append(item)
    archive_hashes = {obj["sha256"] for obj in manifest["archives"].values()}
    archive_hashes.update(obj["source"]["sha256"] for obj in cpu.load(cpu.SPEC/"wheels.json") if "source" in obj)
    return dict(files=pinned, downloads=list(missing.values()), missing_download_bytes=sum(e["size"] for e in missing.values()),
                cache_write_bytes=additions + sum(e["size"] for key,e in missing.items() if key in archive_hashes))


def show(args):
    base = cpu.BASE
    profiles = [args.profile] if args.profile else (list(PROFILES) if args.action == "status" else ["cpu"])
    if len(profiles) > 1 and (args.target or args.python312):
        raise ValueError("--target 및 --python312 사용 시 해당 --profile도 지정하세요.")
    manifest = cpu.load(cpu.SPEC/"assets.json")
    files, shared = shared_assets(base, manifest, args.archives)
    result = dict(hardware=hardware(), shared_components=str(base), shared_assets=shared,
                  profiles={}, python_bootstrap=cpu.load(cpu.SPEC/"python.json"))
    controller = target_for("cpu", base)
    result["cpu_controller"] = dict(path=str(controller), metadata=inspect_env("cpu", controller),
                                    required_for_product_cli=True)
    for profile in profiles:
        target = target_for(profile, base, args.target)
        info = inspect_env(profile, target, deep=args.deep or args.action == "check")
        variable = PROFILES[profile][1]
        entry = dict(environment=info, session_variable=variable, reference_install_bytes=PROFILES[profile][3],
                     evidence=evidence(profile, base, bool(info["configured"] or info.get("metadata_matches")), runs=args.runs, env_root=target))
        if info.get("metadata_matches"):
            entry["evidence"]["environment_configured"] = None
        if args.action == "plan":
            if profile == "cpu":
                plan = cpu_plan(base, manifest, files, args.seed, args.community)
            else:
                from profile_assets import plan as package_plan
                if args.python312:
                    check_python(args.python312, (3,12,10))
                plan = package_plan(profile,base,args.sources,include_python=args.python312 is None)
            entry["archives"] = plan
            # Keep archive replenishment distinct from what an intact installation needs.
            stage_python_bytes = 0
            if profile == "amd-stages" and not args.python312:
                stage_python_bytes = cpu.load(cpu.SPEC/"windows-amd-stages.json")["python"]["tools_bytes"]
            entry["disk"] = dict(cache_root=str(base), cache_write_bytes=plan["cache_write_bytes"],
                                 stage_base_python_reference_bytes=stage_python_bytes,
                                 install_reference_bytes=PROFILES[profile][3], target_free_bytes=free_bytes(target),
                                 cache_free_bytes=free_bytes(base), includes_pip_temp=False)
            entry["download_to_reuse_healthy_env_bytes"] = 0 if info["configured"] or info.get("metadata_matches") else None
        result["profiles"][profile] = entry
    print(json.dumps(result, ensure_ascii=True, indent=2))
    if args.action == "check" and not all(x["environment"]["configured"] for x in result["profiles"].values()):
        raise ValueError("선택 환경 무결성 검사 실패. 표시된 부품을 확인하세요.")


def run(args):
    profile = args.profile or "cpu"
    if (args.deep or args.runs) and args.action not in ("plan","status","check"):
        raise ValueError("--deep 및 --runs는 조회와 검사에만 사용합니다.")
    if args.target and profile == "cpu":
        raise ValueError("CPU 기본 환경은 제품의 검증/.venv를 사용합니다. 이동 시 새 저장소 사본에서 구성하세요.")
    if args.python312 and profile != "amd-stages":
        raise ValueError("--python312는 amd-stages 전용입니다.")
    args.sources = list(args.source or [])
    if args.seed:
        args.sources.append(args.seed)
    if profile == "cpu" and args.source:
        if len(args.sources) != 1:
            raise ValueError("CPU는 하나의 --seed 공급 폴더를 지정하세요.")
        args.seed = args.sources[0]
    if profile != "cpu" and (args.community or args.hf_login or args.archives):
        raise ValueError("모델 확보 옵션은 공유 모델을 관리하는 CPU 구성에 사용하세요.")
    if args.pci and (args.action != "smoke" or profile not in ("amd-asr","nvidia-cuda")):
        raise ValueError("--pci는 전사 GPU의 smoke 명령에 사용하세요.")
    if args.action == "smoke":
        from profile_smoke import smoke
        smoke(profile, target_for(profile, cpu.BASE, args.target), args.pci)
        return True
    if args.action in ("plan","status") or (args.action == "check" and profile != "cpu"):
        show(args)
        return True
    if profile == "cpu":
        return False
    from profile_assets import prepare, stage_python
    target = target_for(profile, cpu.BASE, args.target)
    if args.action == "prepare":
        if args.python312:
            check_python(args.python312,(3,12,10))
        directories = prepare(profile, cpu.BASE, args.sources, args.offline)
        if profile == "amd-stages" and not args.python312:
            stage_python(cpu.BASE, args.sources, args.offline)
        result = dict(action="prepared", sources=[str(p) for p in directories])
    else:
        result = install_gpu(profile,cpu.BASE,args.sources,target,args.offline,args.python312,acquire=args.action=="all")
    print(json.dumps(dict(profile=profile, **result), ensure_ascii=True))
    return True
