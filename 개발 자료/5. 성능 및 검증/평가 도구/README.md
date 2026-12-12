# 로컬 전사 비교 도구

새로 추론하지 않고 보존된 결과판을 비교한다. Python 3.13.13, NumPy 2.2.6으로 검증했다. 기존 작업에 대한 경고 재계산에만 저장소의 `완성품/프로그램/quality.py`를 읽는다. Git 내부에는 도구와 비어 있는 검수 양식만 둔다. 원문, 원음, 검수 페이지, 입력 장부, 결과 JSON과 차이 좌표는 모두 Git 밖에 둔다. [검증 사례와 지표의 한계](<../../2. 프로젝트 지식베이스/실사용 전사 평가.md>)

## 1. 시작과 등록

PowerShell에서 저장소 최상위를 기준으로 아래 변수에 실제 경로를 지정한다. 프로그램 경로를 바꾸거나 새 환경을 설치할 필요가 없다.

```powershell
$py = '기존 CPU 가상환경의 Scripts\python.exe 전체 경로'
$t = '.\개발 자료\5. 성능 및 검증\평가 도구'
$root = 'Git 밖의 동일한 평가 자료 상위 폴더'
& $py -B -X utf8 "$t\test_evaluate.py"
& $py -B -X utf8 "$t\register.py" $root meeting01 '원래 작업\job.json' '독립 기준.txt' --split development --level user --version 1 --keyword '예시어'
$c = "$root\meeting01\case.json"
& $py -B -X utf8 "$t\evaluate.py" $c "$root\meeting01\v1"
```

- 독립 기준문은 제목·화자명·시각을 제외한 UTF-8 평문이다. AI 초안은 `ai`, 사용자가 전체 확인한 기준은 `user`, 시험 대본은 `script`로 둔다. 무음 대조군만 빈 파일과 `--silence`를 쓴다. `--keyword`는 반복 가능하다. 제품 전사를 그대로 기준문으로 등록하지 않는다.
- 통화·회의·잡음·다화자 등 조건별로 익명 ID를 부여한다. 자료군 전체를 같은 root 아래 둔다. 조정에 쓴 음원은 development로 고정한다. 전혀 참고하지 않은 독립 자료만 holdout으로 등록한다. 같은 원음 또는 PCM 해시의 교차 등록을 거부한다. 다른 인코딩, 잘라낸 구간, 같은 대화·참가자의 누출은 해시만으로 걸러지지 않으므로 사람이 그룹을 지정해 함께 분리한다. 시험 전에 기준문, 모델·규칙, 평가 단위와 허용 차이를 동결한다.
- 장부에는 원본 해시, PCM 해시, 트랙, 길이, 입력 파일 위치와 해시를 둔다. 주변 자료의 이동·수정 시 기존 판을 덮어쓰지 말고 변경 이유·이전 장부 해시·확정 범위를 남겨 새 ID로 등록한다. 결과판 JSON은 `job.json`와 같은 폴더의 `<revision_id>.json`이다. 역할이 다른 장부와 환경을 섞지 않는다.
- 첫 통화는 기존 AI 마크다운과 연구 자료 형식을 위한 전용 어댑터 `review.py`를 쓴다. `sources.json`의 pcm, judgments, edits, major, report가 각각 path, sha256을 갖고 seed를 고정한다. 일반 비교기는 이 자료나 특정 검수 건수를 요구하지 않는다.

## 2. 후보 평가

```powershell
& $py -B -X utf8 "$t\evaluate.py" $c "$root\meeting01\pair1" --candidate A='기존\job.json' --candidate B='신규\job.json'
& $py -B -X utf8 "$t\evaluate.py" $c "$root\meeting01\review1" --candidate A='기존\job.json' --candidate B='기존\job.json' --warnings B='다른규칙.json' --labels A='판정.json' --labels B='판정.json'
```

`--candidate`를 쓰면 장부의 기본 목록을 대체한다. 이름은 영숫자·한글·밑줄·하이픈을 쓴다. 여러 모델의 결과를 한 표로 본다. 입력이 같아도 모델 이외에 장치·정밀도·언어·사전 처리·후처리·라이브러리가 다르면 복합 조건 비교라고 표시한다. job을 주면 결과판 SHA-256과 작업·판 식별자, 장부의 PCM 해시를 대조한다. 결과 JSON만 주면 원음 해시·트랙·길이만 대조하며 PCM 검증과 작업 단위 측정이 제한된다. 장부상의 해시 비교는 매번 실물 원음을 재디코딩하는 검사가 아니다.

- 결과는 `report.md`, `report.json`, `이름.edits.json`이다. 다른 결과는 같은 경로에 덮어쓰지 않는다. 변경 없는 재실행은 바이트 일치를 요구한다. JSON의 실행 설정·모델 리비전·단계별 실행 기록·도구 및 규칙 해시를 함께 확인한다. 시각은 변환 음원 기준 ms이고 구간의 끝은 제외한다. 차이 좌표는 정규화 문자열의 0부터 시작하는 반열린 범위다.
- 독립 경고 목록은 `{"result_sha256":"결과판 해시","regions":[{"start_ms":100,"end_ms":600}]}`이다. 기본 경고는 비교하는 시점의 공통 코드로 재계산한다. 이전 규칙과 직접 대조할 때는 두 경고 목록을 각각 고정한다. VAD 근거 자체가 없으면 경고 성능은 미측정이다.
- 사용자 판정 JSON에는 `case_hash`(보고서의 값), `result_sha256`, `coverage`(sample 또는 full), `labels`를 둔다. 예시 행은 `{"id":"E1","stratum":"random","start_ms":100,"end_ms":600,"verdict":"error","critical":true,"meaning_error":true,"tags":["omission"]}`이다. 정상은 normal, 보류는 unsure, 모르는 의미 오류는 null이다. 오류와 정상을 구분하는 **사람의 판정은 결과판마다 별도**로 만든다. 검출 단위는 한 행이며 겹치지 않는 짧은 발언 또는 정확한 오류 범위를 권한다. 보류는 분모에서 빠진다. 중요도는 미리 정의해 기록한다.
- `--truth 'confirmed-v1.json'`은 같은 사례의 **해당 시간 전체를 빠짐없이 확정한 문구만** 포함하는 표본에 쓴다. 새 모델에도 같은 구간 기준문을 쓸 수 있다. 이전 모델의 정오 판정은 넘기지 않는다. 단어 중점이 범위 안에 있는 결과를 연결해 구간별 편집거리 합을 기준 문자 합으로 나눈다. 불확실 태그·보류·공란은 제외하고, 단위 시각이 부족하면 미측정이다. 경계에 걸린 단어나 겹침은 별도 검토한다. 이 수치는 전체 기준 CER을 대체하지 않는다.
- 사용자/대본 기준에서 `case.json`에 선택적으로 `events`를 둔다. 예를 들어 기준이 '예'로 시작하면 `{"span":[0,1],"text":"예","tags":["response","utterance"],"speaker":"A","start_ms":350,"end_ms":550}`이다. span은 정규화한 기준의 문자 범위다. overlap, response, name, term, number, unit 등 필요한 태그를 붙인다. 적은 시각은 실제 확인한 경계만 허용한다. 동시 발화는 화자별 사건을 따로 적고 기준의 선형 순서에 따른 불이익도 따로 살핀다. 비언어음은 원칙적으로 문자 CER에서 제외한 별도 구간으로 기록한다.
- `--measurements A='실측.json'`은 별도 계측 장부를 묶는다. 구조는 `{"result_sha256":"대표 판 해시","scope":"측정 구간과 조건","hardware":"시험 장비","runs":[{"success":true,"wall_s":10,"ram_peak_bytes":1000},{"success":false}]}`이다. 같은 입력과 설정으로 실제 실행한 시도만 넣는다. vram_peak_bytes, gpu_mean_w, gpu_wh, system_mean_w, system_wh는 선택이다. 성공 건의 실측 항목별 수·중앙값·범위와 전체 시도 및 성공 수를 구한다. 데이터가 없는 전력이나 에너지를 추산하지 않는다.

## 3. 첫 통화의 판정 이력

```powershell
& $py -B -X utf8 "$t\review.py" $root
& $py -B -X utf8 "$t\review.py" $root --import-json '검수-01.json' --reason '1차 청취 확인'
& $py -B -X utf8 "$t\evaluate.py" "$root\case.json" "$root\판정1" --labels "Turbo=$root\confirmed-v1.json"
```

위 예제의 root는 첫 통화의 case.json이 있는 위치다. 이미 만들어진 검수 HTML이 있으면 바로 열어도 된다. 처음에는 두 전사문을 접어 둔다. 원음부터 듣고 두 문장이 모두 잘못됐을 가능성도 검토한다. 판정 구간을 가능한 좁히고, 단순 비교와 의미 변화, 누락, 부정, 숫자, 화자, 겹침, 시각을 나눠 기록한다. 전체 문구가 확실하지 않으면 문구 입력을 비워 둔다. 중간에 중단하면 JSON을 저장한다. 다시 시작할 때 최신 JSON을 먼저 불러온다. 이전 내보내기를 잘못 합치지 않도록 변경 ID를 확인한다.

v0은 사용자 확정 0건이다. 가져오기는 표본 키와 시간 범위를 검사해 바뀐 항목과 이유, 직전 파일 해시를 갖는 새 판을 추가한다. 명시한 행만 병합한다. 잘못 확정한 행은 보류로 수정해 새 판을 만든다. 검수 JSON은 제출자의 신원을 인증하지 않으므로 AI가 생성한 답안을 사용자 판정으로 취급하지 않는다. 운영 결과판과 원음은 그대로 유지한다.
