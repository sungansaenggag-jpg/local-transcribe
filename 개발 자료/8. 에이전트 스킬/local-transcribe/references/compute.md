# 장치 선택과 실행 확인

이 명령은 v1.1.0 개발판의 공통 CLI를 사용한다. 기존 v1.0.0 설치에 연결돼 있으면 CPU 명령을 그대로 사용한다. 개발판을 선택하려면 그 프로그램 폴더를 `LOCAL_TRANSCRIBE_APP`에, 별도 부품 폴더를 사용하는 경우 그 위치를 `LOCAL_TRANSCRIBE_COMPONENTS`에 지정한다.

1. `compute-status`에서 Windows가 감지한 CPU·그래픽카드, 프로필별 설치 상태·실제 추론 근거, 제품의 품질 검증 범위를 확인한다. 빠른 조회는 전사하지 않는다. 필요한 경우에만 `{"deep":true}`를 `--stdin`으로 보내 설치 파일을 검사한다. 부품이 부족하면 `setup_guide`의 수동·자동 구성 절차를 안내한다. 부품 다운로드는 사용자가 구성 작업을 요청한 경우에만 진행한다. 드라이버는 자동으로 바꾸지 않는다.
2. AMD 전사는 `amd-rocm`과 Turbo 조합을 쓴다. AMD Large-v3는 실제 추론 연구 후 품질 기준 미달로 제품 전사에서 보류했다. CPU Large-v3는 지원한다. NVIDIA의 `nvidia-cuda`는 Turbo·Large-v3 각각의 제품 경로가 있고 프로젝트의 실물 GPU 검증은 대기 중이다. 카드 이름이나 설치 성공만으로 추론 성공을 보고하지 않는다.
3. 전사용 GPU에서 이전 진단이 없거나 환경이 바뀌었을 때에만 선택 장치·모델의 실물 진단을 실행한다. `devices`에 예를 들어 `{"backend":"amd-rocm","model":"turbo","test":true}`를 보낸다. 진단 대상 카드를 구별해야 하면 실제 PCI 주소를 `pci`에 지정한다. 응답의 해당 장치에서 `ready`, `actual`, 물리 장치, 결과 구간 수를 확인한다. 매 요청에 진단을 반복할 필요는 없다.
4. 아래 조합은 AMD 전사와 선택 단계의 **두 환경**이 모두 있어야 한다. 전사만 GPU로 요청하면 `device`만 지정한다. 단어 시각이나 화자 구분 자체는 `align`·`speakers`로 켜고, 실행 위치는 `align_device`·`speakers_device`로 각각 선택한다. 선택하지 않은 단계의 기본 장치는 CPU다. CPU 전사에 AMD 선택 단계만 연결할 수도 있다. `capabilities`에 장치·모델을 지정하면 그 조합의 허용값을 확인할 수 있다.

```powershell
python -I -B $t compute-status
'{"backend":"amd-rocm","model":"turbo","test":true}' | python -I -B $t devices --stdin
$id = [guid]::NewGuid().ToString()
$q = @{job_id=$id; settings=@{model='turbo'; language='ko'; device='amd-rocm'; align='word'; align_device='amd-rocm'; speakers='auto'; speakers_device='amd-rocm'}}
$q | ConvertTo-Json -Compress -Depth 4 | python -I -B $t transcribe '.\회의.m4a' --stdin
@{job_id=$id} | ConvertTo-Json -Compress | python -I -B $t execution-info --stdin
```

| 요청 | 스킬 명령과 판정 |
|---|---|
| 현재 진행·오류 | `status {job_id}`로 단계와 시도 번호, 선택 단계 오류를 확인한다. 취소는 `cancel {job_id,attempt_id}`, 같은 설정으로 재개는 `resume {job_id}`다. |
| 실제 연산 장치 | `execution-info {job_id,revision_id?}`로 해당 판의 단계별 요청·실제 장치, 백엔드, 정밀도, 물리 장치와 CPU 대체 여부를 확인한다. 구버전 결과에 근거가 없으면 미기록으로 둔다. |
| GPU 부분 재전사 | `retry-segment` 요청에 `device:"amd-rocm"`, `model:"turbo"`처럼 넣는다. 실제 적용 장치는 후보 응답의 `execution`에서 확인한다. 후보 생성은 기존 판을 바꾸지 않는다. 범위와 승인 절차는 [구간 검토](<review.md>)에 있다. |
| GPU 전사 실패 후 CPU로 재시도 | 사용자 선택 후 `retry-cpu {"job_id":"…","stage":"transcribe"}`. 원래 모델을 유지한 새 CPU 작업이 반환된다. `fallback_from.job_id`는 실패한 GPU 작업 번호다. |
| 정렬·화자 단계만 CPU로 복구 | 사용자 선택 후 같은 명령에 `stage:"align"` 또는 `"speakers"`를 준다. 원래 작업의 체크포인트를 이용한다. 이미 마친 전체 전사를 다시 요청하지 않는다. |

사용자가 명시한 장치나 모델을 실행할 수 없으면 실패한 단계와 원인을 먼저 전달한다. 후보 반영과 이전 판 복원에는 기존의 대상별 승인 절차를 사용한다.
