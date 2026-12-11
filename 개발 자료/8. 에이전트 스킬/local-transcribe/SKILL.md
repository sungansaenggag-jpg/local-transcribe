---
name: local-transcribe
description: Transcribe local audio or video on this Windows PC. 녹음·통화·회의 받아쓰기, 영상 자막, 화자 구분, 전사 품질 검토와 선택 구간 재전사에 사용한다.
---

# 로컬 녹음 전사

현재 프로젝트에서 사용자 수준 스킬의 보조 도구를 호출한다. 도구는 이 PC에 설치한 전사 프로그램과 작업 저장소를 사용한다. 음원·결과는 로컬에 두고 기본 답변에는 작업 번호, 상태와 파일 링크만 담는다. 결과 JSON·자막 전체를 읽거나 외부 전사 서비스에 보내지 않는다.

```powershell
$t = Join-Path $env:USERPROFILE '.agents/skills/local-transcribe/scripts/transcribe.py'
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
python -I -B $t probe '.\회의.m4a'
```

- **어떤 언어·트랙인가.** WAV(PCM), MP3, M4A·MP4(AAC)를 분석한다. 단일 트랙은 자동 선택한다. 여러 트랙 중 요청에 맞는 트랙이 명확하면 `probe`의 정수 번호를 쓴다. 선택이 불분명할 때만 묻는다.
- **어떻게 전사할까.** 보통 Turbo·CPU·시간 정렬 끄기·화자 분리 끄기로 시작한다. 발화 언어는 한국어 `ko`(기본), 영어 `en`, 일본어 `ja`다. 단어 시각 요청은 `align:"word"`, 화자 구분 요청은 `speakers:"auto"`, 정확히 두 사람이면 숫자 `2`를 쓴다. 일본어 정렬 단위는 문자다. 화자·단어 시각이 필요 없는 SRT는 기본 전사로 생성된다.
- **설정·환경 확인.** 설치 상태는 `doctor`, 허용값·기본값·제약은 `capabilities --setting speakers`처럼 조회한다. `--setting`을 생략하면 전체 설정표다. 선택 기능은 요청에 `validate_only:true`를 넣어 사전 확인할 수 있다. 검증 조합의 선택지만 전달한다.
- **CPU·GPU 선택.** 기본은 CPU다. 사용자가 가속 또는 특정 장치를 원하면 `compute-status`로 그래픽카드·설치 상태와 진단 근거를 구분해 확인한다. 단계별 설정, GPU 진단, CPU 재시도와 실제 실행 장치 조회는 [연산 장치 사용법](<references/compute.md>)을 따른다. 명시한 모델·장치를 유지한다. 환경 추가 설치나 CPU 재시도는 사용자 선택을 확인한 뒤 진행한다.
- **저장.** 아래 예의 파일·언어·형식을 요청에 맞춘다. 요청 파일명으로 추가 저장할 때만 `--copy 형식 새경로`를 쓴다. 기존 파일에 덮어쓰지 않는다. 별도 경로 요청이 없으면 `files`의 원래 경로를 안내한다. JSON은 항상 보존되며 기본 추가 출력은 TXT·MD·SRT다.

```powershell
$id = [guid]::NewGuid().ToString()
$q = @{job_id=$id; settings=@{language='ko'; export=@('md')}}
$q | ConvertTo-Json -Depth 5 -Compress | python -I -B $t transcribe '.\회의.m4a' --stdin --copy md '.\회의록.md'
```

긴 작업은 같은 작업 번호를 보존하고 완료까지 확인한다. 중복 호출, 취소·재개, 부분 완료는 [작업 관리](<references/jobs.md>)를 따른다. 품질 검토·원음 구간 재생·후보 생성·선택 반영은 [구간 검토](<references/review.md>)를 따른다. **후보 반영과 과거 판 복원은 사용자가 해당 대상과 변경을 명시적으로 승인한 뒤에만 실행한다.**
