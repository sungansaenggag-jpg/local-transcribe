# AMD 실행 환경 구성

v1.1.0에서 환경을 자동으로 선택 구성하거나 복구하려면 [선택 환경 구성 안내](<선택 환경 구성 안내.md>)를 참조하세요.

CPU 설치를 완료한 Windows x64에서 필요한 GPU 환경만 추가한다. 세 환경은 동일한 모델·FFmpeg·PCM 작업 저장소를 사용하고 단계가 바뀔 때 별도 프로세스를 시작한다.

CPU와 AMD 전사에는 CPython 3.13.13 x64, 정렬·화자 분리에는 별도 CPython 3.12.10 x64를 사용한다. 이 CPU·GPU 가상환경을 독립 경로에 새로 설치했을 때의 파일 합계는 각각 3.57 GiB, 6.97 GiB, 6.06 GiB였다. AMD 정렬 전용 Python은 NuGet 압축본 14,515,433바이트, 압축을 푼 `tools`는 39,179,342바이트였다. 모델, 공급 캐시와 기반 Python은 가상환경 용량 외에 계산한다. 환경별로 필요한 다운로드와 설치 후 점유량은 [선택 구성의 용량표](<선택 환경 구성 안내.md>)에서 확인한다.

## 1. 고정된 파일 준비

- CPU 부품은 [기존 구성 안내](<환경 구성 안내.md>)를 따른다.
- AMD 전사 환경은 [ASR 장부](<../../개발 자료/3. 기술 및 부품 명세/windows-amd-asr.json>)와 [CPU wheel 장부](<../../개발 자료/3. 기술 및 부품 명세/wheels.json>)를 사용한다. CPU CT2를 제외하고 ROCm SDK core·libraries와 ROCm용 CT2 4.9.2 wheel을 사용한다. CT2 배포 ZIP 안에서 Python 3.13 Windows x64 파일을 꺼낸다. 기존 CPU wheel을 모두 갖춘 경우 추가 공급처 원본 세 파일의 크기 합계는 1,323,249,614바이트다.
- 선택 단계는 [Python과 99개 패키지 장부](<../../개발 자료/3. 기술 및 부품 명세/windows-amd-stages.json>)의 파일명·주소·SHA-256을 사용한다. NuGet의 공식 Python 아카이브에서 `tools/python.exe`를 사용한다. Julius wheel은 CPU 공급 폴더에서 재사용하거나 같은 해시를 가리키는 CPU 장부의 원본과 조립 명세로 재현한다. 같은 SHA-256으로 재사용할 수 있는 CPU 패키지는 37,632,846바이트다. 모델은 어느 환경에도 복사할 필요가 없다.
- 공급자가 묶어 배포한 SDK 세부 부품, torchvision과 torchcodec도 검증한 핀을 유지한다. 선택 단계 환경에는 CT2·faster-whisper·전체 WhisperX를 설치할 필요가 없다. 두 종류의 ROCm DLL 디렉터리를 시스템 PATH에 추가하지 않는다.

## 2. 별도 가상환경 생성

저장소 최상위에서 아래 예시의 Python 경로와 아카이브 폴더를 실제 경로로 지정한다. `--archives`를 여러 번 주면 기존 wheel 폴더를 함께 검색한다. 새로 만들 대상 폴더만 `--target`으로 지정한다. `--target`을 생략하면 SHA-256 점검만 한다. 설치가 중단된 폴더는 확인용으로 보존하고 새 빈 경로로 재시도한다. 도구는 새 환경 생성 시점에 고정 파일을 확인하고 인터넷 접속 없이 설치한다.

```powershell
& 'C:/Python313/python.exe' '완성품/환경 구성/prepare_amd.py' asr --archives '완성품/검증/wheels' --archives 'D:/AMD-ASR' --target '완성품/검증/.venv-rocm'
& 'D:/Python312/tools/python.exe' '완성품/환경 구성/prepare_amd.py' stages --archives '완성품/검증/wheels' --archives 'D:/AMD-Stages' --target '완성품/검증/.venv-rocm-stages'
```

## 3. 실제 추론 확인

[연산 장치 CLI](<../사용 안내/연산 장치 CLI.md>)의 ASR 정밀 진단과 짧은 시험 음원을 사용한다. 선택 단계는 `stage_execution`에 실제 GPU 출력의 순전파 횟수, 정밀도, 장치 번호·PCI 주소, 버전을 남긴다. 연구에서 파일 잠금 오류를 일으킨 MIOpen 합성곱은 선택 단계 작업자에서만 끈다. 파일 디코딩은 기존 FFmpeg가 맡고 추론에는 PCM을 전달한다.

선택 단계 작업자는 CPU 설치본 WhisperX 3.8.7rc1의 순수 Python 모듈 여섯 개를 SHA-256 확인 후 원래 이름공간으로 읽는다. CPU의 네이티브 패키지 폴더는 새 인터프리터의 검색 경로에 추가하지 않는다. 연구용 이름공간 치환은 제품에서 필요하지 않다. [모듈별 원본 해시](<../프로그램/whisperx-stage-source.json>) · [WhisperX BSD 2-Clause 원문](<../../개발 자료/3. 기술 및 부품 명세/외부 고지/WhisperX-BSD.txt>)
