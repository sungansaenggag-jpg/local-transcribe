# WhisperX 음성 인식 모델 보관 기록

다운로드 날짜는 2026-12-09(한국 시간)이다. 프로젝트의 `작업에 필요한 부품/2. 음성 인식 모델`에 두 모델을 보관했다.

| 로컬 폴더 | Hugging Face 고정 리비전 | 원본 파일 | 원본 크기 |
| --- | --- | ---: | ---: |
| [faster-whisper-large-v3](faster-whisper-large-v3/) | [`edaa852ec7e145841d8ffdb056a99866b5f0a478`](https://huggingface.co/Systran/faster-whisper-large-v3/tree/edaa852ec7e145841d8ffdb056a99866b5f0a478) | 7 | 3,090,839,273바이트 |
| [faster-whisper-large-v3-turbo](faster-whisper-large-v3-turbo/) | [`0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf`](https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo/tree/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf) | 7 | 1,621,668,947바이트 |

터보 모델의 요청 주소는 현재 `dropbox-dash/faster-whisper-large-v3-turbo`로 연결된다. [기존 Hugging Face 주소](https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo)

## 파일과 무결성

각 폴더의 원본 파일은 `.gitattributes`, `README.md`, `config.json`, `model.bin`, `preprocessor_config.json`, `tokenizer.json`, `vocabulary.json`이다. `model.bin`은 FP16 가중치 파일이다. 각 `MODEL-SOURCE.json`에는 배포처, 고정 리비전, 파일 크기 및 SHA-256을 기록한다. 가중치는 Hugging Face의 LFS SHA-256으로, 나머지 원본 파일은 고정 리비전의 Git 블롭 해시로 확인했다.

## WhisperX 호환성과 오프라인 이전

두 모델 모두 CTranslate2의 `WhisperSpec` 형식이며 모델 바이너리 버전은 6, 규격 리비전은 3이다. WhisperX `3.8.7rc1`은 `--model`에 전달한 경로를 faster-whisper의 로더로 넘긴다. 로더는 기존 로컬 폴더를 열고 해당 폴더의 토크나이저와 전처리 설정을 읽는다. WhisperX의 소스와 모델 파일 형식으로 호환성을 확인했다. 실제 음성 추론은 실행하지 않았다. [WhisperX 로더](https://github.com/m-bain/whisperX/blob/8d8e43bf3698dd1df4b011c0f1a8dd1d468ae365/whisperx/asr.py#L522-L532) · [faster-whisper 1.2.0 로더](https://github.com/SYSTRAN/faster-whisper/blob/v1.2.0/faster_whisper/transcribe.py#L609-L674)

다른 컴퓨터에서는 모델 폴더 전체를 복사한 뒤 `--model`에 복사한 폴더의 경로를 지정한다. 음성 인식 가중치와 토크나이저는 해당 폴더에서 읽는다. 완전 오프라인 실행을 위해 대상 컴퓨터에는 WhisperX와 실행 의존성이 필요하다. 단어 정렬이나 화자 분리를 사용한다면 해당 모델과 필요한 데이터도 준비해야 한다. [WhisperX 실행 흐름](https://github.com/m-bain/whisperX/blob/8d8e43bf3698dd1df4b011c0f1a8dd1d468ae365/whisperx/transcribe.py#L125-L245)

## 라이선스

두 CTranslate2 배포본의 원본 모델 카드에는 `license: mit`로 표시되어 있으며, 각 저장소에는 별도 라이선스 파일이 없다. 모델 폴더마다 OpenAI Whisper GitHub의 MIT 원문을 `LICENSE.openai-whisper.txt`로 복사해 함께 보관했다. 원문의 SHA-256은 `b5d65a59060e68c4ff940e1eddfa6f94b2d68fdf58ed7f4dd57721c997e35e9d`이다. OpenAI의 Hugging Face `whisper-large-v3` 모델 카드는 해당 배포본을 Apache-2.0으로 표시한다. [Systran 모델 카드](https://huggingface.co/Systran/faster-whisper-large-v3) · [터보 모델 카드](https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo) · [OpenAI Whisper MIT 원문](https://github.com/openai/whisper/blob/86098128c0b4f24f0e2aa2994de830614b474227/LICENSE) · [OpenAI Hugging Face 모델 카드](https://huggingface.co/openai/whisper-large-v3)
