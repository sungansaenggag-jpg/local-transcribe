# Windows x64 NVIDIA CUDA 선택 환경

v1.1.0에서 환경을 자동으로 선택 구성하거나 복구하려면 [선택 환경 구성 안내](<선택 환경 구성 안내.md>)를 참조하세요.

이 절차는 Windows x64에 NVIDIA용 실행 부품을 한 번 구성할 때 사용한다. 기본 CPU 환경을 먼저 준비한 후 필요한 PC에만 CUDA 가상환경을 추가한다. CPU, ROCm, CUDA 작업자는 각각의 Python으로 실행하고 설치한 모델 파일과 FFmpeg PCM을 공유한다. 카드가 없는 PC에서도 환경 설치와 라이브러리 점검까지 가능하다.

## 고정 조합

| 부품 | 사용할 버전 | 역할 |
|---|---|---|
| Windows x64 CPython | 3.13.13 | CPU 설치와 기반 인터프리터 공유 |
| CTranslate2 · faster-whisper · WhisperX | 4.6.0 · 1.2.0 · 3.8.7rc1 | 기존 CT2 모델을 사용하는 전사와 부분 재전사 |
| PyTorch · torchaudio · torchvision | 2.8.0+cu128 · 2.8.0+cu128 · 0.23.0+cu128 | Windows cp313 CUDA 12.8 빌드, 정렬과 화자 분리 |
| pyannote.audio · torchcodec | 4.0.4 · 0.7.0 | Community-1과 기존 PCM 입력 경로 |

PyTorch의 Windows 2.8.0 공식 조합과 세 Windows x86-64 휠을 선택했다. CTranslate2 Windows wheel에는 CUDA 백엔드가 포함된다. faster-whisper의 GPU 연산에는 CUDA 12 계열 cuBLAS와 cuDNN 9가 필요하다. 카드·드라이버·연산 정밀도가 실제 모델 추론을 지원하는지는 대상 PC에서 진단한다. CUDA 12.8 Update 1의 대응 Windows 드라이버는 572.61 이상이며 CUDA 12.x의 제한된 마이너 버전 호환 하한은 528.33이다. 특정 카드에서의 최소 제품 사양은 실물 검증 후 결정한다. 이 구성은 시스템 드라이버, 전역 PATH, 전체 CUDA Toolkit을 설치하지 않는다. [PyTorch Windows 버전표](https://pytorch.org/get-started/previous-versions/) · [CTranslate2 설치 조건](https://opennmt.net/CTranslate2/installation.html) · [faster-whisper GPU 구성](https://github.com/SYSTRAN/faster-whisper#gpu) · [NVIDIA Windows 드라이버 표](https://docs.nvidia.com/cuda/archive/12.8.1/cuda-toolkit-release-notes/index.html)

CT2 4.6.0 태그의 설치 문서에는 음성 모델에 cuDNN 8이 필요하다고 적혀 있으나, 고정 Windows wheel에 포함된 DLL은 cuDNN 9.1.0.70이며 ctranslate2.dll이 cudnn64_9.dll을 참조한다. 해당 wheel과 PyTorch 휠의 실물 검사가 이 프로젝트에서 대상 조합을 판정하는 근거다. [CT2 4.6.0 태그의 설치 문서](https://github.com/OpenNMT/CTranslate2/blob/v4.6.0/docs/installation.md) · [고정판의 Windows DLL 로더](https://github.com/OpenNMT/CTranslate2/blob/v4.6.0/python/ctranslate2/__init__.py)

## 확보와 오프라인 설치

1. [기존 환경 구성 안내](<환경 구성 안내.md>)에 따라 기반 Python, CPU용 고정 wheel 보관 폴더, 사용할 모델과 FFmpeg를 준비한다. 운영 중인 CPU 또는 AMD 가상환경에 설치할 필요가 없다.
2. [CUDA 부품 장부](<../../개발 자료/3. 기술 및 부품 명세/windows-nvidia-cuda.json>)의 components 세 파일을 공식 URL에서 받아 완성품/검증/cuda-wheels에 저장한다. wheel은 압축을 풀거나 파일명을 바꾸지 않는다. 기존 [CPU wheel 장부](<../../개발 자료/3. 기술 및 부품 명세/wheels.json>)에서 같은 파일 104개를 재사용한다. 이 장부와 [Python 장부](<../../개발 자료/3. 기술 및 부품 명세/python.json>)가 나머지 아카이브의 URL·해시·고정 버전·이용 조건을 제공한다.
3. 저장소 루트에서 다음 예시의 Python 경로를 현재 설치에 맞춰 실행한다. 이미 준비한 로컬 wheel만 읽고 SHA-256을 확인한다. 첫 줄만 실행하면 설치 전에 무결성만 검증한다.

```powershell
& 'C:/Python313/python.exe' '완성품/환경 구성/prepare_amd.py' cuda --archives '완성품/검증/wheels' --archives '완성품/검증/cuda-wheels'
& 'C:/Python313/python.exe' '완성품/환경 구성/prepare_amd.py' cuda --archives '완성품/검증/wheels' --archives '완성품/검증/cuda-wheels' --target '완성품/검증/.venv-cuda'
```

구성 도구는 빈 새 경로에서 가상환경을 생성하고 설치 후 pip check를 실행한다. 다른 경로를 사용하면 LOCAL_TRANSCRIBE_CUDA_ENV에 그 가상환경의 절대경로를 지정한다. 실패한 설치를 기존 환경에 덮어쓰지 않는다. 누락·손상된 파일명을 확인하고 고정 wheel을 다시 받아 새 대상 폴더에서 재시도한다.

## CUDA 독립 연구에서 측정한 설치 용량

아래 신규 다운로드는 CUDA를 처음 조사한 시험의 기록이다. 선택 구성 도구로 새 가상환경을 만든 시험에서는 이 공급본을 재사용해 추가 다운로드가 0바이트였고 새 CUDA 가상환경은 7.55 GiB였다. [독립 설치·복구 기록](<../../개발 자료/2. 프로젝트 지식베이스/기술 비교/선택 환경 설치 및 복구 검증.md>)

| 항목 | 바이트 | GiB |
|---|---:|---:|
| 기존 wheel 폴더에서 재사용한 104개 | 220,745,817 | 0.21 |
| 공식 공급처에서 신규 수신한 cu128 wheel 3개 | 3,473,604,198 | 3.23 |
| 빈 보관 폴더에서 준비할 107개 wheel 전체 | 3,694,350,015 | 3.44 |
| 새 가상환경 파일 31,077개 합계 | 8,103,593,290 | 7.55 |

모델·FFmpeg·기반 Python·드라이버·개인 작업과 임시 설치 캐시는 표에서 제외했다. Python 설치 원본은 29,143,512바이트다. 가상환경과 wheel 전체를 동시에 보관할 때에는 두 항목의 합 약 10.99 GiB에 설치 중 임시 공간이 추가로 필요하다. 표는 파일 길이 합계를 나타내며 디스크 할당 단위에 따라 실제 점유량은 달라진다.

Windows에서 SHA-256이 일치한 107개 wheel을 인터넷 없이 새 가상환경에 설치하고 pip check를 통과했다. CUDA 런타임 버전 12080, cuBLAS 12.8.4, cuDNN 9.10.2를 DLL 함수로 확인했다. torch/lib의 대상 DLL 11개를 로드하고, 실제 로드된 CT2의 cuDNN 함수 포인터가 이 폴더의 cudnn64_9.dll을 참조하는 것까지 확인했다. torch 빌드 표시는 12.8이고 HIP 값은 비어 있었다. 전사·정렬·화자 모듈을 가져올 수 있었으며 제품의 CUDA 환경 점검을 통과했다. PyTorch와 CT2의 CUDA 장치 수는 모두 0이었다. CUDA 커널 실행, 모델별 품질과 GPU 메모리 사용량은 NVIDIA 실물 시험 대상이다.

## 공급처 이용 조건

공식 wheel의 저작권 고지 및 제3자 라이선스를 보존한다. torch·torchvision 코드에는 BSD 3-Clause, torchaudio에는 BSD 2-Clause가 적용된다. NVIDIA DLL과 부속 구성요소에는 해당 라이선스와 재배포 범위가 별도로 적용된다. 개발 저장소에는 URL·해시·설치 안내를 담고 wheel과 DLL 실물은 로컬에서 확보한다. GPU 드라이버는 하드웨어에 맞춰 사용자가 별도 관리한다. Community-1 모델의 기존 인증·이용약관도 유지된다. [CUDA 부품 장부의 wheel 내부 고지 경로](<../../개발 자료/3. 기술 및 부품 명세/windows-nvidia-cuda.json>) · [CUDA EULA](https://docs.nvidia.com/cuda/eula/index.html) · [cuDNN 이용 조건](https://docs.nvidia.com/deeplearning/cudnn/backend/latest/reference/eula.html)
