"""Read-only inventory for the optional CPU models in the workbench."""
import json

from runtime import BASE, Problem

PARTS = BASE / "검증용 부품"
SPEAKER_FOLDER = PARTS / "4. 화자 분리 모델/pyannote-speaker-diarization-community-1"
ALIGN_MODELS = {"ko": "wav2vec2-large-xlsr-korean", "ja": "wav2vec2-large-xlsr-53-japanese",
                "en": "WAV2VEC2_ASR_BASE_960H"}


def alignment_folder(language):
    return PARTS / "3. 시간 정렬 모델" / language / ALIGN_MODELS[language]


def speaker_assets():
    return [SPEAKER_FOLDER / path for path in ("config.yaml", "segmentation/pytorch_model.bin",
            "embedding/pytorch_model.bin", "plda/plda.npz", "plda/xvec_transform.npz")]


def stage_assets(stage, language):
    return alignment_assets(language) if stage == "align" else speaker_assets()


def alignment_assets(language):
    folder = alignment_folder(language)
    files = ["MODEL-SOURCE.json"]
    if language == "en":
        files.append("wav2vec2_fairseq_base_ls960_asr_ls960.pth")
    else:
        files += ["config.json", "preprocessor_config.json", "vocab.json"]
        files += (["model.safetensors", "tokenizer_config.json"] if language == "ko"
                  else ["pytorch_model.bin", "special_tokens_map.json"])
    resources = [folder / f for f in files]
    punkt = BASE / "데이터/nltk_data/tokenizers/punkt_tab/english"
    resources.extend(punkt / name for name in ("abbrev_types.txt", "collocations.tab",
                                               "ortho_context.tab", "sent_starters.txt"))
    return resources


def require_files(paths):
    missing = [str(p) for p in paths if not p.is_file() or p.stat().st_size == 0]
    if missing:
        raise Problem("MODEL_MISSING", "요청한 선택 기능의 로컬 모델과 언어 데이터를 확인하세요.", 3,
                      missing=missing)


def alignment_version(language):
    info = json.loads((alignment_folder(language) / "MODEL-SOURCE.json").read_bytes())
    return info.get("revision") or info["files"][0]["sha256"]


def feature_info(paths, name, unit=None):
    try:
        require_files(paths)
        return dict(model=name, unit_type=unit, ready=True)
    except Problem as exc:
        return dict(model=name, unit_type=unit, ready=False, reason=exc.info)


def optional_inventory():
    return {"align": {lang: feature_info(alignment_assets(lang), model,
                                         "character" if lang == "ja" else "word")
                      for lang, model in ALIGN_MODELS.items()},
            "speakers": feature_info(speaker_assets(), SPEAKER_FOLDER.name)}
