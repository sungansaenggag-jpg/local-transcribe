# 에이전트용 도구 사용 지침

완성품/프로그램 폴더에서 검증 가상환경의 Python으로 `cli.py <명령> -`를 실행한다. 표준입력에는 UTF-8 JSON 객체 하나를 보내고 표준출력 전체를 JSON 하나로 읽는다. GUI와 같은 작업 저장소에 기록된다. PowerShell에서 한국어 입출력을 사용할 때는 다음과 같이 시작한다.

```powershell
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$python = '..\검증\.venv\Scripts\python.exe'
'{}' | & $python -X utf8 cli.py doctor -
'{}' | & $python -X utf8 cli.py capabilities -
'{"execution_path":"nonbatched"}' | & $python -X utf8 cli.py capabilities -
```

## 전사 요청과 상태 확인

현재 응답의 `api_version`은 문자열 `"1"`, 기능 명세의 `schema_version`은 `"4"`다. `settings_schema_version`은 전체 전사에서 `"3"`, 부분 전사에서 `"1"`이다. 버전을 바꾼 설치에서는 실제 응답을 다시 조회한다.

1. `doctor`에서 기본 전사 환경을 확인한다. `capabilities`의 모델 준비 여부, `optional_features`, `settings`의 타입·기본값·허용값을 읽는다. 전체 전사와 부분 전사의 설정표는 서로 다르다. `probe`에 실제 입력 절대 경로를 보내고 선택 가능한 트랙을 확인한다.
2. `transcribe`에 `validate_only:true`를 붙여 설정과 선택 부품을 먼저 확인한다. 실행할 때는 이 필드를 생략하고 새 작업에 UUID `job_id`를 한 번 발급한다. 같은 입력·설정을 재전송할 때 같은 작업 번호를 쓴다. 아래 예는 시간 정렬과 두 화자를 선택한 검사용 요청이다.

```json
{
  "input": "C:\\녹음\\회의.m4a",
  "settings": {"model":"turbo","language":"ko","align":"word","speakers":2,"export":["md","srt"]},
  "validate_only": true
}
```

3. 긴 `transcribe`를 별도 프로세스에서 실행하고 `status`에 같은 `job_id`를 보낸다. `stage`는 실제 단계명이다. 시작·끝 시각의 단위는 밀리초이고 끝점은 범위에서 제외한다. 입력 트랙 번호는 정수다.
4. `completed`면 `files`의 실제 경로를 사용한다. `partial`이면 `error`, `optional_stages`, `optional_errors`를 읽고 남은 결과를 사용자에게 보여 준다. `checkpoints.transcribe`에 최초 결과판과 해시가 있다. `export`에 `job_id`, `revision_id`, 선택적 `formats`를 넘겨 해당 판을 내보낸다. 현재 저장된 JSON은 출력 선택과 별개다.

## 검토와 수정

| 순서 | 명령과 필드 | 확인할 결과 |
|---|---|---|
| 판 읽기 | `list-jobs {}`, `view {job_id, revision_id?}` | 작업별 상태, 본문과 근거. 선택적 필드를 생략하면 현재 판을 읽는다. |
| 후보 구간 찾기 | `review {job_id, revision_id?}` | 의심 이유와 범위. 정상 반복도 경고될 수 있으므로 오류 확정에 쓰지 않는다. |
| 원음 듣기 | `preview {job_id, revision_id?, start_ms, end_ms}` | 선택 트랙의 재생 파일. 30초 이내 범위를 쓴다. |
| 부분 전사 | `retry-segment {job_id, expected_revision_id, candidate_id, start_ms, end_ms, model?, vad?, attempt_id?}` | 새 UUID 후보와 비교 자료. 원본·후보·이웃 발언·경계와 적용 차단 이유를 함께 읽는다. |
| 후보 다시 조회 | `review {job_id, candidate_id}` | 저장된 후보와 품질 근거 |
| 선택 반영 | `apply-candidate {job_id, expected_revision_id, candidate_id}` | 사용자가 선택한 경우에 실행한다. 새 현재 판과 이전 판을 보존한다. |
| 복원 | `restore-revision {job_id, expected_revision_id, revision_id}` | 선택한 과거 판의 내용을 새 판으로 복원한다. |

`expected_revision_id`는 결정을 내릴 때 읽은 현재 판이다. 충돌하면 최신 판을 다시 읽고 비교한다. 같은 후보 번호에 다른 구간이나 조건을 덮어쓰지 않는다. 숫자·이름·반복 발언은 원음을 확인한다. 일반 발언에서 부분 재전사가 새 오류를 만든 시험도 있다.

## 프리셋, 취소와 복구

- `save-preset {name,settings}`로 조합을 저장하고 `presets {}`로 이름과 판 번호를 얻는다. 이름은 1~80자다. 저장 가능한 항목은 `model`, `language`, `align`, `speakers`, `export`다. 전사 요청의 `preset`에는 `{"name":"회의","version":1}`처럼 지정한다. 이번 작업의 `settings`가 우선한다.
- 전체 작업을 취소하려면 `status`에서 현재 `attempt_id`를 읽고 `cancel {job_id,attempt_id}`를 보낸다. 부분 전사를 취소하려면 요청 시 발급한 시도 번호를 사용한다. 종료 확인 후 전체 작업은 `resume {job_id}`로 재개한다. 입력이 이동했으면 같은 파일의 새 `input`을 지정한다. 저장된 설정, 모델 버전, 입력·결과 해시가 일치해야 한다.
- 응답에는 `api_version`, `status`, `stage`, `files`, `error`가 있다. 종료 코드 0은 요청 처리 성공, 2는 입력·설정, 3은 환경·실행·저장, 5는 판·요청 충돌이다. 조회 명령의 성공과 조회된 전사 작업의 상태를 따로 확인한다. 재시도 전 오류의 `code`, `retryable`, `stage`를 읽는다.
- 파일 손상이 의심되면 유지보수 명령 `python verify_installation.py --packages`를 검증 환경에서 실행한다. 결과 경로를 임의로 조합하거나 작업 JSON을 직접 고치지 않는다. 실행 가능한 PowerShell 예제 (로컬 근거 69f9a31589f3) · [전체 설정](<../../완성품/사용 안내/최종 기능 및 설정 목록.md>)
