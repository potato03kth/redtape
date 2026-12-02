"""로컬 가짜 폼을 상대로 CLI 전체 흐름을 돌린다. 실제 사이트에는 접속하지 않는다."""

import json

import pytest

from src import ledger as L

from conftest import INFO, NAME_TO_KEY, ROWS, write_xlsx

EXPECTED = [  # ROWS를 완성 답안으로 펼친 것
    {"장소": "테스트 도서관", "지역": "⑤ 광주", "시설유형": "② 도서관", "수업": "(나)전기", "성별": "여자", "만족1": "매우 그렇다", "만족2": "매우 그렇다", "의견": None},
    {"장소": "테스트 도서관", "지역": "⑤ 광주", "시설유형": "② 도서관", "수업": "(나)전기", "성별": "남자", "만족1": "그렇다", "만족2": "매우 그렇다", "의견": "재밌어요"},
    {"장소": "테스트 도서관", "지역": "⑤ 광주", "시설유형": "② 도서관", "수업": "(나)전기", "성별": "여자", "만족1": "매우 그렇다", "만족2": "보통이다", "의견": None},
]


def _ledger(work, name="a.xlsx"):
    p = work / "log" / "submissions.jsonl"
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if json.loads(x)["file"] == name]


def _received(mock):
    out = []
    for s in mock.submissions:
        a = {NAME_TO_KEY[k]: (v if v != "" else None) for k, v in s["answers"].items()}
        out.append(a)
    return out


@pytest.fixture
def xlsx(work, form):
    return write_xlsx(form, work / "입력자료" / "a.xlsx", INFO, ROWS)


def test_run_end_to_end(cli, cfg_path, xlsx, mock, work):
    r = cli(cfg_path, "run", xlsx, input="제출\n")
    assert r.returncode == 0, r.stdout + r.stderr
    # 화면에 들어간 값이 엑셀의 완성 답안과 정확히 같다
    assert _received(mock) == EXPECTED
    led = _ledger(work)
    assert [e["result"] for e in led] == [L.SUBMITTING, L.SUCCESS] * 3
    assert [e["response_id"] for e in led if e["result"] == L.SUCCESS] == [s["responseId"] for s in mock.submissions]
    shots = work / "evidence" / "a"
    for rid in "123":
        for f in (f"{rid}_p1.png", f"{rid}_p2.png", f"{rid}_before_submit.png"):
            assert (shots / "dry-run" / f).exists() and (shots / "submit" / f).exists()
        assert (shots / "submit" / f"{rid}_success.png").exists()
    stages = [(e["stage"], e["status"]) for e in map(json.loads, (work / "log" / "process.jsonl").read_text(encoding="utf-8").splitlines())]
    assert stages == [("check", "ok"), ("dry-run", "ok"), ("confirm", "ok"), ("submit", "ok")]

    # 다시 돌려도 중복 제출하지 않는다
    r = cli(cfg_path, "run", xlsx, input="제출\n")
    assert r.returncode == 0, r.stdout
    assert len(mock.submissions) == 3
    assert "이미 제출된 행 3개 건너뜀" in r.stdout

    st = cli(cfg_path, "status", xlsx)
    assert "success 3" in st.stdout and "남은 행: 0 / 3" in st.stdout


def test_run_declined_submits_nothing(cli, cfg_path, xlsx, mock, work):
    r = cli(cfg_path, "run", xlsx, input="아니요\n")
    assert r.returncode == 0
    assert mock.submissions == [] and _ledger(work) == []
    assert "confirm  declined" in cli(cfg_path, "status", xlsx).stdout


def test_dry_run_never_posts(cli, cfg_path, xlsx, mock):
    r = cli(cfg_path, "dry-run", xlsx)
    assert r.returncode == 0, r.stdout
    assert mock.submissions == [] and mock._n == 0


def test_submit_requires_successful_dry_run(cli, cfg_path, xlsx, mock):
    r = cli(cfg_path, "submit", xlsx)
    assert r.returncode == 1 and "dry-run 기록이 없어" in r.stdout
    assert mock.submissions == []
    assert cli(cfg_path, "dry-run", xlsx).returncode == 0
    assert cli(cfg_path, "submit", xlsx).returncode == 0
    assert _received(mock) == EXPECTED


def test_check_failure_stops_before_browser(cli, cfg_path, work, form, mock):
    x = write_xlsx(form, work / "입력자료" / "b.xlsx", INFO, [["1", "여자 ", None, None, None]])
    r = cli(cfg_path, "run", x, input="제출\n")
    assert r.returncode == 1 and "검증 실패" in r.stdout
    assert mock._n == 0 and mock.submissions == []


@pytest.mark.parametrize("drift, says", [
    ("option", "문항 '만족2': 보기가 다릅니다. 화면에만 있음: ['전혀 그렇지 않다'], config에만 있음: ['그렇지 않다']"),
    ("order", "문항 '만족2': 보기가 다릅니다. 순서나 개수가 다릅니다"),
    ("question", "문항 '만족1': 질문 문구가 다릅니다"),
    ("required", "문항 '의견': 필수 여부가 다릅니다. 화면: 필수, config: 선택"),
    ("custom", "문항 '시설유형': 직접입력 칸이 화면에 없고"),
    ("missing", "문항 '성별'(uuid u-sex)이(가) 화면에 0개입니다"),
])
def test_drift_stops_whole_run(cli, cfg_path, xlsx, mock, work, drift, says):
    mock.drift = drift
    r = cli(cfg_path, "run", xlsx, input="제출\n")
    assert r.returncode == 1
    assert "화면이 config.yaml과 다릅니다(drift)" in r.stdout and says in r.stdout
    assert mock.submissions == [] and _ledger(work) == []


def test_click_that_does_not_select_stops_before_submit(cli, cfg_path, xlsx, mock, work):
    mock.drift = "dead"
    r = cli(cfg_path, "run", xlsx, input="제출\n")
    assert r.returncode == 1 and "클릭 후 선택된 보기가 []입니다" in r.stdout
    assert mock._n == 0 and mock.submissions == [] and _ledger(work) == []


@pytest.mark.parametrize("mode", ["server_error", "no_success", "error_redirect", "no_id"])
def test_failure_after_click_stops_and_blocks_rerun(cli, cfg_path, xlsx, mock, work, mode):
    assert cli(cfg_path, "dry-run", xlsx).returncode == 0
    mock.mode = mode
    r = cli(cfg_path, "submit", xlsx)
    assert r.returncode == 1 and "자동 재시도는 하지 않습니다" in r.stdout
    led = _ledger(work)
    # 첫 행에서 멈추고 다음 행으로 넘어가지 않는다
    assert {e["row_id"] for e in led} == {"1"}
    assert led[-1]["result"] == L.FAILED_AFTER_CLICK

    # 사이트가 정상으로 돌아와도, 사람이 판정하기 전에는 시작하지 않는다
    mock.mode = "ok"
    n = len(mock.submissions)
    r = cli(cfg_path, "submit", xlsx)
    assert r.returncode == 1 and "제출 여부가 불명인 행" in r.stdout
    assert len(mock.submissions) == n
    assert "제출 여부 불명: 1" in cli(cfg_path, "status", xlsx).stdout

    # 출력된 안내대로 판정을 적으면 이어서 진행된다
    line = next(x for x in r.stdout.splitlines() if "안 들어갔다면" in x).split(": ", 1)[1].strip()
    with (work / "log" / "submissions.jsonl").open("a", encoding="utf-8") as fp:
        fp.write(line + "\n")
    r = cli(cfg_path, "submit", xlsx)
    assert r.returncode == 0, r.stdout
    assert _received(mock)[-3:] == EXPECTED


def test_response_id_fallback_when_body_is_gone(cli, cfg_path, xlsx, mock, work):
    mock.mode = "fast_redirect"
    r = cli(cfg_path, "run", xlsx, input="제출\n")
    assert r.returncode == 0, r.stdout
    ok = [e for e in _ledger(work) if e["result"] == L.SUCCESS]
    assert [e["response_id"] for e in ok] == [s["responseId"] for s in mock.submissions]


def test_synthetic_data_flow(cli, cfg_path, offline_cfg_path, work, mock):
    """합성 데이터는 로컬 가짜 폼에서는 끝까지 돌지만, 실제 주소로는 제출 단계에 가지 않는다."""
    r = cli(cfg_path, "debug-data", "성인", "--n", "4", "--seed", "7", "--humanize", "3")
    assert r.returncode == 0, r.stdout
    x = work / "입력자료" / "_합성_성인_s7.xlsx"
    bad = work / "입력자료" / "_합성_성인_s7_실수3.xlsx"
    assert cli(cfg_path, "check", bad).returncode == 1
    assert cli(cfg_path, "run", x, input="제출\n").returncode == 0
    assert len(mock.submissions) == 4

    r = cli(offline_cfg_path, "submit", x)
    assert r.returncode == 1
    r = cli(offline_cfg_path, "run", x, input="제출\n")
    assert r.returncode == 1  # 실제 주소는 접속 단계(dry-run)에서 실패하거나, 제출 전에 거부된다
    assert len(mock.submissions) == 4
