"""Compact setup inventory for GUI and agent clients. No model is loaded by this command."""
import sys
from runtime import APP, BASE, RUNS, Problem


def summary(args):
    deep = args.get("deep", False)
    if type(deep) is not bool:
        raise Problem("INVALID_INPUT", "deep에는 true 또는 false를 지정하세요.")
    setup = APP.parent / "환경 구성"
    if not setup.is_dir():
        setup = APP.parents[1] / "완성품/환경 구성"
    sys.path.insert(0, str(setup))
    from hardware_status import status, evidence
    from profile_install import PROFILES, inspect_env, target_for

    profiles = {}
    for name in PROFILES:
        target = target_for(name, BASE)
        info = inspect_env(name, target, deep=deep)
        installed = (target/"Scripts/python.exe").is_file()
        healthy = bool(info["configured"] or info.get("metadata_matches"))
        proof = evidence(name, BASE, healthy, runs=RUNS, env_root=target)
        profiles[name] = dict(installed=installed, configured=info["configured"],
                              metadata_matches=info.get("metadata_matches"),
                              issues=info["issues"][:3], issue_count=len(info["issues"]),
                              inference=proof["current_inference"], models=proof.get("asr_models", {}),
                              quality_reference=proof["project_quality_reference"],
                              current_quality=proof["current_quality"])
    return dict(hardware=status(), profiles=profiles, setup_guide=str(setup/"선택 환경 구성 안내.md"))
