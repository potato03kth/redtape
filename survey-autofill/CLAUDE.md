# survey-autofill

재단의 참가자 만족도 설문(왈라 폼, form.kosac.re.kr)에 **수업 현장에서 실제로 받은 응답**을
브라우저 자동화로 대리 입력하는 도구. 손으로 한 명씩 입력하던 50분을 수업 후 배치 실행으로 바꾸는 것이 목적.

## 절대 원칙

1. **실패하면 그 자리에서 멈춘다.** 자동 재시도 금지. 재시도는 중복 제출을 만든다.
2. **사이트의 정상 흐름을 그대로 탄다.** API 직접 호출·토큰 재현·analytics 이벤트 조작 금지.
   Playwright로 실제 폼 화면을 사람처럼 채우고 제출 버튼을 누른다.
3. **응답자 데이터는 git에 올리지 않는다.** (`.gitignore` 참고)
4. **실제 폼에는 실제로 받은 응답만 입력한다.** 답을 생성·추정·보간해서 제출하지 않는다.
   리커트 기본값은 "예외만 손 들기" 수집 방식을 그대로 옮긴 것일 뿐이다.
   (현장에서 전원에게 "아니면 손 드세요"로 받은 응답 = 손 안 든 사람은 기본값)
   디버깅용 합성 데이터(randomizer, humanizer)는 표시가 붙고, 로컬 가짜 폼 외에는 제출되지 않는다.
   이 차단을 풀거나 우회하는 코드를 넣지 않는다.

## 사용자 레이어

| 누가 | 무엇을 만지나 |
|---|---|
| 일반 사용자(대리 입력자) | **엑셀 하나.** `python main.py run <xlsx>` 한 줄로 끝까지 간다. `status`로 진행 상황을 본다. |
| 고급 사용자 | 엑셀 생성 규약(`config.yaml`, `template`), 단계별 명령(`check`/`dry-run`/`submit`), 디버깅용 합성 데이터(`debug-data`, 설정은 `debug.yaml`). 거기까지다. |

편집할 수 있는 것은 코드가 아니라 설정 파일(편집 레이어)에 둔다. 폼이 바뀌면 `config.yaml`, 디버깅 강도를 바꾸려면 `debug.yaml`만 고친다.

## 구조와 각 요소의 이유

```
survey-autofill/
├── CLAUDE.md          # 이 파일
├── pyproject.toml
├── config.yaml
├── debug.yaml         # 디버깅용 합성 데이터 설정(편집 레이어)
├── main.py
├── src/
│   ├── schema.py      # config.yaml 로드·스키마 완성도 검사
│   ├── preprocess.py
│   ├── ledger.py      # 제출 원장(append-only)
│   ├── process.py     # 파일별 단계 진행 기록(append-only)
│   ├── template.py    # 엑셀 템플릿 생성
│   ├── synthetic.py   # 디버깅용 합성 데이터 (randomizer, humanizer)
│   ├── debugcfg.py    # debug.yaml 로드·검증
│   └── submit.py
├── tests/             # pytest. 로컬 가짜 폼(tests/mockform.py)으로 브라우저 흐름까지 검증
├── 입력자료/
│   ├── _template_성인.xlsx
│   ├── _template_아동.xlsx
│   └── 2026-12-03_고실마을.xlsx
├── log/
│   ├── submissions.jsonl
│   ├── process.jsonl
│   └── run_YYYYMMDD-HHMMSS.log
├── evidence/
│   └── 2026-12-03_고실마을/
└── .gitignore
```

| 요소 | 이유 |
|---|---|
| `CLAUDE.md` | 라파의 Claude Code가 세션마다 읽는다. 없으면 원칙과 맥락을 매번 다시 설명해야 한다. |
| `pyproject.toml` | 의존성(playwright, openpyxl, pyyaml) 버전 고정. 라파를 다시 설치해도 같은 환경이 나와야 한다. |
| `config.yaml` | 폼 스키마(필드 UUID·질문·보기 화이트리스트·페이지 경계)와 실행 설정을 한곳에 둔다. 재단이 폼을 바꾸면 여기만 고친다. |
| `main.py` | 명령 진입점은 하나만 둔다. ssh로 붙어서 명령 한 줄로 끝낼 수 있게. |
| `src/preprocess.py` | 엑셀을 읽어 응답자별 완성 답안을 만들고 검증한다. **네트워크를 쓰지 않아서** 입력 실수를 몇 초 만에 잡는다. 브라우저 쪽과 분리한 이유가 이것이다. |
| `src/submit.py` | 사이트에 접근하는 유일한 모듈. 네트워크·브라우저 관련 문제는 전부 여기서만 생긴다. |
| `입력자료/_template_<폼>.xlsx` | `config.yaml`의 화이트리스트로 **엑셀 드롭다운**을 만든 빈 양식. 오타가 입력 단계에서 아예 생기지 않는다. 폼이 바뀌면 재생성한다. 성인/아동 폼의 문항이 달라서 폼마다 하나씩 만든다. |
| `입력자료/*.xlsx` | 수업당 파일 1개. 시트1 `수업정보`(공통값), 시트2 `참가자`(사람별 값). 공통값을 한 번만 적으려고 시트를 나눴다. |
| `log/submissions.jsonl` | 제출 원장. append-only. 재실행할 때 완료된 행을 건너뛰는 근거(중복 방지)이자 감사 기록이다. |
| `log/process.jsonl` | 파일별 단계 기록(check, dry-run, confirm, submit). "이 파일 어디까지 했지?"에 답한다. `status`가 읽는다. |
| `src/synthetic.py` | 실전 데이터 없이 흐름을 돌려 보는 디버깅 도구. randomizer는 화이트리스트 안에서 고른 가짜 응답자 파일을, humanizer는 사람이 낼 법한 입력 실수를 넣은 파일을 만든다. 숨김 시트 `_합성데이터`와 `합성-` row_id로 표시되고, 표시가 있으면 로컬 가짜 폼에만 제출된다. |
| `tests/` | 촘촘한 테스트. 검증 규칙, 원장·진행 기록, 그리고 가짜 폼에 실제 브라우저로 입력해 **화면에 들어간 값이 엑셀의 완성 답안과 같은지**, 실패 시 멈추는지, 재실행 시 중복이 없는지 확인한다. 실제 사이트에는 접속하지 않는다. |
| `log/run_*.log` | 실행별 상세 로그. 실패 원인을 추적하는 용도라 원장과 섞지 않는다. |
| `evidence/` | 행마다 페이지별·제출 직전·success 화면 스크린샷. "이 응답 진짜 넣었냐"는 질문에 대한 증빙이고, dry-run 결과를 눈으로 확인하는 수단이다. |
| `.gitignore` | `입력자료/*.xlsx`(템플릿 제외), `log/`, `evidence/` 제외. 응답자 데이터 보호. |

좋은 코드는 거추장스럽지 않게, 좋은 테스트는 거추장스러울 만큼 촘촘하게. 코드를 바꾸면 `pytest`를 돌린다.

## 설치 (라파)

```
cd survey-autofill
python3 -m venv .venv && . .venv/bin/activate
pip install -e .            # 테스트까지: pip install -e '.[dev]'
playwright install --with-deps chromium
```

테스트: `pytest` (브라우저 테스트 포함 약 1분). Playwright 기본 chromium 대신 다른 실행 파일을 쓰려면
`PW_CHROMIUM_EXECUTABLE=/경로/chrome pytest`.

## 명령

일반:
```
python main.py run    <xlsx>         # check → dry-run → 스크린샷 확인 후 '제출' 입력 → submit
python main.py status <xlsx>         # 단계별 마지막 기록, 행별 제출 상태, 남은 행 수
```

고급:
```
python main.py template [성인|아동]  # config.yaml → 입력자료/_template_<폼>.xlsx 생성 (생략 시 둘 다)
python main.py check   <xlsx>        # 전처리 + 검증만 (네트워크 X)
python main.py dry-run <xlsx>        # 실제 폼에 끝까지 채우되 제출 버튼은 안 누름, 페이지별 스크린샷
python main.py submit  <xlsx>        # 실제 제출. 이 파일의 성공한 dry-run 기록이 없으면 거부
```

디버깅 전용 (실제 제출 불가):
```
python main.py debug-data <성인|아동> [--n 20] [--seed 1] [--humanize K] [--kinds 유형,유형]
  # 입력자료/_합성_<폼>_s<seed>.xlsx, --humanize면 입력 실수 K개를 넣은 _실수K.xlsx도 함께
```

humanizer 실수 유형 (`src/synthetic.py`의 `ALL_KINDS`):

| 묶음 | 유형 |
|---|---|
| 값 변형 (참가자 칸·수업정보 공통값) | 뒤 공백, 앞 공백, 전각 공백, NBSP 공백(웹에서 복사), 보이지 않는 문자(폭 없는 공백), 띄어쓰기 빠뜨림/추가, 번호 기호 빠뜨림(`⑤ 광주`→`광주`), 번호를 숫자로(`⑤`→`5`), 끝에 마침표, 줄바꿈 포함 |
| 칸 | 다른 문항 보기(옆 칸 값을 잘못 적음), 보기 번호만 적음(`2`), 필수칸 비움 |
| 행 | row_id 중복, row_id 비움 |
| 수업정보 | 공통값 변형, 공통값 비움 |
| 단독 | 머리글 오타 (머리글이 틀리면 행 검증 전에 멈추므로 다른 유형과 섞지 않는다) |

테스트는 유형마다, 그리고 섞은 경우마다 check가 넣은 실수를 모두 잡는지 확인한다.

`debug.yaml`에서 조절하는 것 (명령줄 옵션이 있으면 그쪽이 우선):

| 항목 | 뜻 |
|---|---|
| `randomizer.n`, `seed` | 합성 응답자 수, seed |
| `humanizer.count` / `row_density` | 파일당 실수 개수 / 응답자 행 대비 실수 비율 |
| `humanizer.sheets`, `fields` | 실수를 넣을 시트, 문항 |
| `humanizer.weights` | 유형별 뽑힐 비율 (0이면 제외) |
| `test.seeds`, `n`, `count` | 섞인 실수 테스트를 몇 개 seed로, 몇 명·몇 개씩 돌릴지 |

조절 인자는 **검증기를 얼마나 세게 시험하느냐**에 관한 것만 둔다. randomizer는 보기 목록에서 균등하게 고르며,
응답 분포(평균·비율·인구 구성 등)를 맞추는 설정이나 그런 설정을 꽂을 자리는 만들지 않는다(원칙 4).

`run`의 확인 단계에서는 `제출`을 정확히 입력해야 진행한다. 그 밖의 입력은 제출 없이 끝낸다.
`--headed`를 붙이면 브라우저 창을 띄운다(데스크톱에서 화면 확인할 때).

`config.yaml`에 `TODO`가 남아 있으면 `template`·`check`·`dry-run`·`submit` 모두 시작하지 않고 남은 항목을 출력한다.

## 엑셀 양식

- 시트 `수업정보`: A열 항목, B열 값. 첫 행은 `폼종류`(성인/아동). 나머지는 `source: 수업정보`인 문항.
- 시트 `참가자`: 1행 머리글. 첫 열 `row_id`, 이후 `source: 참가자`인 문항이 config 순서대로.
  - 리커트 문항(`default`가 있는 문항)은 **빈칸 = 기본값**. 손 든 사람만 그 칸에 실제 답을 적는다.
  - `default`가 없는 문항은 빈칸이면 미응답으로 보고, 필수 문항이면 검증 실패.
- 숨김 시트 `_보기`: 드롭다운 원본. 손대지 않는다.

## 처리 흐름

### preprocess (`check`, 그리고 dry-run/submit 시작 시 항상 실행)
1. `수업정보` 시트로 폼 종류(성인/아동)와 공통값을 읽는다.
2. `참가자` 시트의 각 행에 공통값과 리커트 기본값을 합친 뒤, 행의 예외 응답으로 덮어써서 완성 답안을 만든다.
3. 검증 (하나라도 실패하면 **전체 중단**, 실패 목록 출력):
   - 모든 값이 해당 문항의 화이트리스트 보기와 **문자 단위로 정확히 일치**하는가 (앞뒤 공백도 다르면 실패)
   - 필수 문항이 모두 채워졌는가
   - `row_id`가 비어 있지 않고 파일 안에서 중복되지 않는가
   - config에 없는 머리글·항목이 없는가 (오타 방지)

### submit (행마다)
1. 원장에 (파일명, row_id) 성공 기록이 있으면 건너뛴다.
   해당 파일에 **결과 불명** 기록(제출 버튼을 누른 뒤 실패·중단)이 하나라도 있으면 시작하지 않는다.
   재단 쪽에서 실제로 들어갔는지 사람이 확인하고 원장에 판정을 추가해야 한다(아래 "결과 불명 처리").
2. **새 브라우저 컨텍스트**를 연다. 폼의 "브라우저에 저장" 임시저장 기능 때문에 같은 컨텍스트를 재사용하면 앞 사람의 답이 미리 채워질 수 있다.
3. 폼 URL로 진입한다. 실행의 첫 행에서는 **drift 검사**를 한다. 화면의 문항·보기가 `config.yaml`과 다르면 전체를 중단한다.
4. 페이지별로 필드 타입에 맞게 입력하고 "다음 →"으로 넘긴다. 클릭할 보기는 화면 문자열과 정확히 일치하는 것만 고르고, 없으면 정지한다.
5. 제출 직전 스크린샷을 저장한다. dry-run이면 여기서 컨텍스트를 닫고 다음 행으로 간다.
6. 원장에 `submitting`을 먼저 적고, 제출 버튼을 누르고, `POST …/api/response/{formId}/submit` 응답을 가로챈다.
7. **성공 판정(둘 다 만족해야 성공):** 가로챈 응답이 200이고 responseId를 확인함 + `/success/{formId}` 페이지 도달.
   responseId는 submit 응답 본문에서 읽고, 제출 직후 페이지가 넘어가 본문이 사라졌으면 페이지가 보낸 submit 요청 본문에서 읽는다(원장의 `response_id_source`).
8. success 스크린샷을 저장하고 원장에 `success`로 기록한 뒤 컨텍스트를 닫는다.
9. 7번이 실패하면 원장에 실패로 기록하고 **즉시 전체 정지.** 다음 행으로 넘어가지 않는다.

순차 실행만 한다. 병렬 금지.

### 원장 형식 (`log/submissions.jsonl`)

한 줄 = 한 이벤트. 한 행의 마지막 이벤트가 그 행의 상태다.

```json
{"file": "2026-12-03_고실마을.xlsx", "row_id": "3", "result": "submitting", "at": "...", "run": "20261203-153000"}
{"file": "2026-12-03_고실마을.xlsx", "row_id": "3", "result": "success", "response_id": "...", "at": "...", "run": "..."}
```

`result` 값: `submitting`(버튼 누르기 직전), `success`, `failed_before_click`(버튼 누르기 전 실패, 미제출 확실),
`failed_after_click`(버튼 누른 뒤 실패, 제출 여부 불명), `manual_submitted` / `manual_not_submitted`(사람이 확인한 판정).

### 결과 불명 처리

마지막 이벤트가 `submitting` 또는 `failed_after_click`인 행이 있으면 submit은 시작하지 않고 그 행을 출력한다.
재단 관리 화면이나 담당자에게 실제 접수 여부를 확인한 뒤, 출력된 안내대로 원장에 한 줄을 추가한다.
- 들어갔다 → `manual_submitted` (재실행 시 건너뜀)
- 안 들어갔다 → `manual_not_submitted` (재실행 시 다시 입력)

## HAR로 확인된 사실 (성인 폼 `ftIyG1pSto90mnlABs1b`)

- 제출 시 브라우저 흐름: `GET /api/response/{formId}/responseId` → `POST /api/response/{formId}/submit` → Next.js 서버액션 `POST /v/{formId}` → `/success/{formId}`로 리다이렉트. Playwright가 실제 화면을 조작하면 이 전부가 사이트 JS에 의해 그대로 일어난다.
- 응답 값 형식: 객관식은 `["보기 문자열"]`, 주관식은 문자열. 보기 문자열에는 `①`, `⑤` 같은 번호 기호까지 포함된다.
- 파악된 필드 (라벨은 추정이므로 스키마 확보 후 확정):

| UUID 앞부분 | 추정 항목 | 관측값 예 |
|---|---|---|
| `882ae9a0` | 교육장소명 (주관식) | 고실마을 작은도서관 |
| `9080aa34` | 지역 | ⑤ 광주 |
| `3256a3e4` | 지역 규모 | ① 대도시(광역시 이상) |
| `0089d76a` | 나이대 | 10대 / 10대 미만 |
| `221fe800` | 장소 유형 | ① 아파트 커뮤니티시설 |
| `109a4fae` | 성별 | 여자 |
| `35d3ffac` | 미확인 (동의 문항 추정) | 네 |
| `0e8a3051` | 수업명 | (경상/호남제주)멈춰라, 헬륨풍선! |
| `d06a8eaf` | 미확인 (시간 관련 문항) | 5분 미만 |
| `febc4b33` 외 14개 | 만족도 리커트 | 매우 그렇다 / 그렇다 |
| `5fc79ce5`, `2018f4fe` | 주관식 | . |

## 미해결 (구현 전에 채울 것)

- [ ] **두 폼의 전체 스키마.** 네트워크탭 필터를 "전체"로 두고 폼에 새로 진입한 뒤 HAR 저장 → `GET /v/{formId}` 문서 응답에서 필드 정의 추출 → `config.yaml` 작성.
- [ ] **아동 폼(`7S5kdMqAuJOQfAivnfcF`) 매핑.** 위와 같은 방법으로 진행. 성인 폼과 필드 UUID가 다르다.
- [ ] `35d3ffac`, `d06a8eaf`의 실제 질문 문구.
- [ ] 리커트 문항별 `default` 값 (현장에서 "아니면 손 드세요"로 물은 기준 답).
- [ ] HAR에서 submit 요청·응답 본문에 responseId가 어떤 키로 들어 있는지 확인.
- [ ] 제출 버튼 문구(`ui.submit_button`), "다음 →" 버튼 문구 확인.
- [ ] 실제 DOM에서 문항 컨테이너 찾기(`src/submit.py`의 `_question_container`)가 맞는지 첫 dry-run에서 확인. 왈라 폼 DOM을 아직 못 봤으므로 문항 문구 기준의 일반적인 탐색으로 짜 두었다.
- [ ] 라파(Ubuntu 24.04, arm64)에서 `playwright install chromium`이 되는지, headless 실행 메모리가 충분한지 실제로 확인.
