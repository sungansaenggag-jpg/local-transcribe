# CPU·AMD·NVIDIA 연산 장치 사용

v1.1.0 개발 브랜치의 Windows CLI 안내다. 기존 명령을 그대로 실행하면 CPU를 사용한다. RX 7900 XTX에서 검증한 GPU 조합은 Turbo와 FP16이다. 전체 전사와 부분 재전사를 GPU로 보낼 수 있다. 변환, 음성 감지와 저장은 CPU가 맡는다. 정렬과 화자 분리는 각각 CPU 또는 RX 7900 XTX의 전용 PyTorch 환경을 선택할 수 있다.

## 화면에서 선택하기

기본 전사 화면의 **전사 장치**는 CPU로 시작한다. AMD 전사를 원하는 경우 **Turbo → AMD GPU**를 선택한다. **장치 확인**에서 실제 카드 이름, 드라이버, 설치 정보, 모델별 추론 기록과 기존 품질 근거를 볼 수 있다. 처음 사용하거나 설치가 바뀐 경우 **추론 시험**을 누른다. **설치 검사**는 설치 파일과 의존성을 확인한다. **구성 안내 열기**는 로컬 설명서를 연다. 화면에서 자동으로 외부 부품을 받지 않는다.

- **전사만 가속**하려면 기본 화면에서 전사 장치만 고른다. AMD Large-v3 전사는 품질 기준 미달로 보류했다. CPU Large-v3는 계속 사용할 수 있다.
- **정렬·화자 분리도 가속**하려면 기본 화면에서 사용할 기능을 켜고 **설정 → 세부 설정·프리셋**에서 각각의 장치를 선택한다. 이 조합을 프리셋으로 저장할 수 있다.
- **실제 사용 장치**는 결과 화면의 **실행 장치**에서 확인한다. 품질 검토의 부분 재전사도 장치와 모델을 선택할 수 있다. 후보는 사용자가 명시적으로 반영할 때까지 현재 판과 분리된다.
- **오류 복구**는 실패 원인을 확인한 뒤 **CPU로 재시도**에서 단계를 고른다. 실패한 GPU 전사는 동일 모델의 별도 CPU 작업을 만든다. 정렬·화자 분리만 실패하면 기존 작업에서 해당 단계를 복구한다. 취소한 작업을 같은 설정으로 계속하려면 **이어서 실행**을 사용한다.

NVIDIA CUDA는 개발 실행 경로다. 설치 또는 장치 감지만으로 추론이 확인되지 않으며, 프로젝트 차원의 NVIDIA 실물 및 품질 검증은 남아 있다. [선택 환경 구성](<../환경 구성/선택 환경 구성 안내.md>) · [스킬 명령 예시](<../../개발 자료/8. 에이전트 스킬/local-transcribe/references/compute.md>)

## 독립 환경 선택과 진단

CPU 환경은 기존 설치 절차로 구성한다. 검증된 ROCm 가상환경이 있으면 `LOCAL_TRANSCRIBE_ROCM_ENV`에 그 폴더를 지정한다. 기본 위치는 `완성품/검증/.venv-rocm`이다. 두 환경은 같은 로컬 모델을 읽는다. ROCm 부품 버전과 공식 출처는 [독립 환경 연구](<../../개발 자료/2. 프로젝트 지식베이스/기술 비교/v1.1.0 AMD 독립 작동 검증.md>)에 있다. 정밀 진단은 기존 시험 음성 폴더 또는 저장소의 공개 시험 자료에 있는 검증된 한국어 WAV를 사용한다.

다음 PowerShell 예시는 저장소 최상위에서 실행한다. 외부 경로의 독립 환경을 쓴다면 첫 줄의 예시 경로를 바꾼다.

```powershell
$env:LOCAL_TRANSCRIBE_ROCM_ENV = 'D:\전사환경\rocm'
$py = '.\완성품\검증\.venv\Scripts\python.exe'
$cli = '.\완성품\프로그램\cli.py'
$OutputEncoding = [Text.UTF8Encoding]::new($false)
'{"test":true}' | & $py -B -X utf8 $cli devices -
& $py -B -X utf8 $cli devices
'{"device":"amd-rocm"}' | & $py -B -X utf8 $cli capabilities -
```

`devices`의 명령 성공은 조회 성공을 가리킨다. 실제 준비 결과는 `devices["amd-rocm"].ready`와 `step`, `code`를 읽는다. 첫 명령은 고정 라이브러리, 모델 파일과 실제 GPU 추론을 검사한다. 다음 조회는 저장된 결과를 사용한다. 드라이버, 주요 파일 정보, 장치 가시성이 바뀌었거나 사용자가 다시 확인하려면 정밀 진단을 실행한다. 여러 카드 중 검증할 카드는 이 명령에 `"pci":"0000:03:00.0"` 형식으로 지정한다. 자신의 진단에서 조회한 주소를 사용한다.

## 전사·후보와 복구

```powershell
@{input='D:\시험\대화.m4a';settings=@{device='amd-rocm';model='turbo';language='ko';align='word';speakers=2}} |
    ConvertTo-Json -Compress | & $py -B -X utf8 $cli transcribe -
```

- 전체 전사의 GPU 요청은 `device=amd-rocm`, 실제 정밀도는 `float16`이다. 기록에서 CT2가 사용하는 장치명은 `cuda`이며, 실제 공급자는 `backend=amd-rocm`과 PCI 주소에서 확인한다.
- `retry-segment`는 원래 작업의 장치를 기본으로 사용한다. 다른 장치를 명시하려면 기존 후보 요청 JSON에 `device`를 추가한다. AMD에서 Large-v3를 요청하면 거부한다. 후보 열람·명시적 반영·되돌리기는 기존과 같다.
- GPU 작업이 실패하면 원인 코드와 마지막 완료 단계를 확인한다. 같은 장치로 이어서 실행하려면 `resume`에 작업 번호를 보낸다. CPU로 재시도하기로 선택했다면 `retry-cpu`에 실패한 전사 작업 번호를 보낸다. 출력에 새 CPU 작업 번호와 `fallback_from`이 있다. 같은 실패 시도에 명령을 반복하면 이미 만든 CPU 작업을 돌려준다.
- `GPU_CLEANUP_PENDING`은 이전 작업자 또는 자식의 종료가 아직 확인되지 않았다는 뜻이다. 종료 확인 뒤 다시 시도한다. `GPU_COMPONENT_MISSING` 또는 `GPU_COMPONENT_INVALID`이면 독립 환경과 필요한 파일을 확인하고, `GPU_DIAGNOSTIC_REQUIRED`이면 정밀 진단을 실행한다. `GPU_OUT_OF_MEMORY`이면 여유 VRAM을 확인하거나 CPU 재시도를 선택할 수 있다.

선택한 구성에서 `LOCAL_TRANSCRIBE_COMPONENTS`로 검증 부품 루트를, `LOCAL_TRANSCRIBE_RUNS`로 작업 저장소를 지정할 수 있다. 기본 폴더는 각각 `완성품/검증`, `완성품/프로그램/runs`이다. 작업 원음·결과·진단 캐시는 로컬에 보관한다.

## 단계별 선택과 복구

전사는 `device`, 정렬은 `align_device`, 화자 분리는 `speakers_device`에서 각각 `cpu`, `amd-rocm`, `nvidia-cuda`를 선택한다. 세 항목의 기본값은 모두 `cpu`다. `align`과 `speakers`는 별도로 기능을 켠다. 부분 재전사는 기존 `retry-segment`의 `device`를 사용한다. 다음은 한국어 E 조합의 `transcribe` 요청 예시다.

```json
{"input":"D:/시험/대화.wav","settings":{"model":"turbo","language":"ko","device":"amd-rocm","align":"word","align_device":"amd-rocm","speakers":"auto","speakers_device":"amd-rocm"}}
```

- `language`는 ko·en·ja, `speakers`는 "off"·"auto"·숫자 2를 지원한다. CPU 전사와 GPU 선택 단계도 조합할 수 있다. ASR의 INT8·FP16 설정은 선택 단계에 전달되지 않는다.
- 제품 CPU와 AMD 전사 환경은 Python 3.13.13을 사용한다. 정렬·화자 분리 전용 환경은 Python 3.12.10과 ROCm 7.2.1이다. 기본 위치는 `완성품/검증/.venv-rocm-stages`, 별도 경로는 `LOCAL_TRANSCRIBE_ROCM_STAGES_ENV`로 지정한다. CPU 사용자에게는 GPU 환경이 필요 없고 GPU 전사만 쓸 때도 선택 단계 환경은 필요 없다.
- `devices.optional_rocm.installed`는 전용 Python 파일의 존재를 나타낸다. 실제 판정은 작업 결과의 `stage_execution.align` 및 `stage_execution.speakers`에서 백엔드, 물리 카드, FP32, 라이브러리 버전, GPU 순전파 횟수를 확인한다. 무음 등에서 순전파가 생략된 모듈은 횟수가 0일 수 있다.
- CPU로 특정 실패 단계를 복구하려면 `retry-cpu`에 `{"job_id":"작업 UUID","stage":"align"}` 또는 `"stage":"speakers"`를 전달한다. 같은 작업 안에서 요청한 단계만 실행하며 이전 체크포인트와 전사판은 보존한다. 다른 실패 단계가 남으면 `partial`이다. `stage_retries`에서 이전 시도와 사유를, 새 판의 `stage_execution`에서 실제 장치와 `cpu_fallback`을 확인한다. 같은 장치로 이어서 실행할 때는 `resume`을 사용한다.
- 독립 환경 구성 파일과 오프라인 설치 절차는 [AMD 실행 환경 구성](<../환경 구성/AMD 실행 환경 구성.md>)에 있다.

## NVIDIA CUDA 후보 경로

CUDA는 선택 설치다. 전사와 부분 재전사는 Turbo·Large-v3 FP16, 시간 정렬과 화자 분리는 PyTorch FP32를 요청한다. 초기 설정은 CPU다. 공개 CPU 안정판과 구분되는 개발 경로이며 현재 프로젝트의 NVIDIA 실물 검증은 대기 중이다. [CUDA 환경 구성](<../환경 구성/NVIDIA 실행 환경 구성.md>)

```powershell
$py = '.\완성품\검증\.venv\Scripts\python.exe'
$cli = '.\완성품\프로그램\cli.py'
$OutputEncoding = [Text.UTF8Encoding]::new($false)
'{"backend":"nvidia-cuda","model":"turbo","test":true}' | & $py -B -X utf8 $cli devices -
'{"backend":"nvidia-cuda","model":"large-v3","test":true}' | & $py -B -X utf8 $cli devices -
'{"device":"nvidia-cuda","model":"turbo"}' | & $py -B -X utf8 $cli capabilities -
```

첫 정밀 진단은 모델 파일과 공개 한국어 음성 해시를 확인하고 그 모델로 FP16 추론을 수행한다. 여러 장치에서는 첫 응답의 `devices.nvidia-cuda.devices`에서 PCI 주소를 골라 같은 요청에 `pci`를 추가한다. Turbo와 Large-v3 진단은 각각 실행한다. 평상시 `devices` 조회는 모델을 로드하지 않는다.

```json
{"input":"D:/시험/대화.m4a","settings":{"language":"ko","model":"turbo","device":"nvidia-cuda","align":"word","align_device":"nvidia-cuda","speakers":"auto","speakers_device":"nvidia-cuda"}}
```

`retry-segment`의 `device` 및 `model`에 원하는 조합을 지정한다. CPU 전사에 CUDA 정렬만 조합할 수도 있다. CUDA 선택 단계는 작업에서 선택한 전사 모델의 장치 진단을 사용한다. 변환과 VAD는 CPU이며 정렬 역추적 및 화자 군집화에도 CPU 처리가 있다. 단계별 실행 정보의 `backend`는 전사에서 `nvidia-cuda`, 선택 단계에서 `torch-cuda`다. 모델 준비 상태와 함께 선택 단계의 실제 순전파 횟수 및 물리 장치를 확인한다.

실패한 GPU 전사는 `retry-cpu` 명령으로 같은 모델의 별도 CPU 작업을 만든다. 정렬·화자 분리에 대해서는 위의 단계별 복구 형식을 사용한다. 부분 재전사 후보는 검토 전까지 원래 판에 반영되지 않는다. [실물 장비 시험 도구](<../../개발 자료/5. 성능 및 검증/시험 코드/verify_cuda.py>)
