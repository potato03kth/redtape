import pytest
from openpyxl import load_workbook

from src import debugcfg, preprocess, synthetic

from conftest import INFO, ROOT, ROWS, write_xlsx


def test_builds_complete_answers(work, cfg, form):
    x = write_xlsx(form, work / "입력자료" / "a.xlsx", INFO, ROWS)
    b = preprocess.build(x, cfg)
    assert not b.synthetic
    assert [r.row_id for r in b.respondents] == ["1", "2", "3"]
    a1, a2, a3 = (r.answers for r in b.respondents)
    # 공통값은 모두에게, 빈 리커트 칸은 기본값, 적힌 칸은 그 값
    assert a1 == {"장소": "테스트 도서관", "지역": "⑤ 광주", "시설유형": "② 도서관", "수업": "(나)전기", "성별": "여자", "만족1": "매우 그렇다", "만족2": "매우 그렇다", "의견": None}
    assert a2["만족1"] == "그렇다" and a2["만족2"] == "매우 그렇다" and a2["의견"] == "재밌어요"
    assert a3["만족2"] == "보통이다"


def _problems(path, cfg):
    with pytest.raises(preprocess.ValidationFailed) as e:
        preprocess.build(path, cfg)
    return e.value.problems


@pytest.mark.parametrize("rows, info, expect", [
    ([["1", "여자 ", None, None, None]], INFO, "'성별' 값 '여자 '"),
    ([["1", "여자", "그렇다 ", None, None]], INFO, "'만족1' 값"),
    ([["1", None, None, None, None]], INFO, "필수 문항 '성별'"),
    ([["1", "여자", None, None, None], ["1", "남자", None, None, None]], INFO, "중복"),
    ([[None, "여자", None, None, None]], INFO, "row_id가 비어"),
    ([["1", "여자", None, None, None]], {"장소": "x", "지역": "광주"}, "[수업정보] '지역' 값 '광주'"),
    ([["1", "여자", None, None, None]], {"지역": "⑤ 광주"}, "[수업정보] 필수 문항 '장소'"),
    ([], INFO, "응답자 행이 없습니다"),
])
def test_validation_catches(work, cfg, form, rows, info, expect):
    x = write_xlsx(form, work / "입력자료" / "a.xlsx", info, rows)
    probs = _problems(x, cfg)
    assert any(expect in p for p in probs), probs


def test_numeric_row_id_and_blank_rows(work, cfg, form):
    x = write_xlsx(form, work / "입력자료" / "a.xlsx", INFO, [[1, "여자", None, None, None], [None] * 5, [2.0, "남자", None, None, None]])
    assert [r.row_id for r in preprocess.build(x, cfg).respondents] == ["1", "2"]


def test_unknown_header_is_rejected(work, cfg, form):
    x = write_xlsx(form, work / "입력자료" / "a.xlsx", INFO, ROWS)
    wb = load_workbook(x)
    wb["참가자"]["C1"] = "만족 1"
    wb.save(x)
    probs = _problems(x, cfg)
    assert any("config에 없는 머리글 '만족 1'" in p for p in probs)
    assert any("머리글 '만족1' 열이 없습니다" in p for p in probs)


def test_unknown_info_item_and_missing_form_kind(work, cfg, form):
    x = write_xlsx(form, work / "입력자료" / "a.xlsx", INFO, ROWS)
    wb = load_workbook(x)
    wb["수업정보"].append(["장 소", "x"])
    wb.save(x)
    assert any("config에 없는 항목 '장 소'" in p for p in _problems(x, cfg))
    wb["수업정보"]["A2"] = None
    wb.save(x)
    assert any("'폼종류' 항목이 없습니다" in p for p in _problems(x, cfg))


# ------------------------------------------------------------ 합성 데이터 (디버깅 전용)

@pytest.mark.parametrize("seed", range(8))
def test_randomizer_output_passes_and_is_flagged(work, cfg, form, seed):
    x = synthetic.randomize(form, work / "입력자료" / f"r{seed}.xlsx", n=15, seed=seed)
    b = preprocess.build(x, cfg)
    assert b.synthetic
    assert len(b.respondents) == 15
    assert all(r.row_id.startswith("합성-") for r in b.respondents)


def test_randomizer_is_deterministic(work, form):
    a = synthetic.randomize(form, work / "a.xlsx", n=10, seed=3)
    b = synthetic.randomize(form, work / "b.xlsx", n=10, seed=3)
    va = list(load_workbook(a)["참가자"].values)
    vb = list(load_workbook(b)["참가자"].values)
    assert va == vb


def _assert_caught(mistakes, probs):
    for m in mistakes:
        if m.kind == "머리글 오타":
            ok = any(f"config에 없는 머리글 '{m.value}'" in p for p in probs)
        elif m.sheet == "수업정보":
            ok = any(p.startswith("[수업정보]") and f"'{m.key}'" in p for p in probs)
        elif m.key == "row_id":
            ok = any(f"[참가자 {m.row}행" in p and ("중복" in p or "비어" in p) for p in probs)
        else:
            ok = any(f"[참가자 {m.row}행" in p and f"'{m.key}'" in p for p in probs)
        assert ok, (m, probs)


# 테스트 강도는 저장소의 debug.yaml(test 항목)에서 읽는다
DEBUG = debugcfg.load(ROOT / "debug.yaml")


@pytest.mark.parametrize("seed", range(DEBUG.test_seeds))
def test_check_catches_every_humanized_mistake(work, cfg, form, seed):
    src = synthetic.randomize(form, work / "r.xlsx", n=DEBUG.test_n, seed=seed)
    bad = work / "bad.xlsx"
    mistakes = synthetic.humanize(src, bad, form, seed=seed, count=DEBUG.test_count,
                                  kinds=DEBUG.active_kinds(), weights=DEBUG.weights, sheets=DEBUG.sheets)
    assert len(mistakes) == DEBUG.test_count
    _assert_caught(mistakes, _problems(bad, cfg))


@pytest.mark.parametrize("kind", synthetic.ALL_KINDS)
def test_each_mistake_kind_is_caught(work, cfg, form, kind):
    applied = 0
    for seed in range(20):  # 값에 따라 적용할 수 없는 유형이 있어 여러 seed를 돈다
        src = synthetic.randomize(form, work / "r.xlsx", n=10, seed=seed)
        bad = work / "bad.xlsx"
        mistakes = synthetic.humanize(src, bad, form, seed=seed, count=2, kinds=[kind])
        if not mistakes:
            continue
        assert all(m.kind == kind or m.kind.startswith(kind + ":") for m in mistakes)
        _assert_caught(mistakes, _problems(bad, cfg))
        applied += 1
    assert applied >= 3, f"'{kind}' 유형이 거의 적용되지 않음"


@pytest.mark.parametrize("bad, hint", [
    ("고실 마을 작은도서관", "고실마을 작은도서관"),
    ("고실마을 도서관", "고실마을 작은도서관"),
    ("지실마을 키움도서관", "지실마을 키움 작은도서관"),
    ("새솔마을 어린이 작은도서관", "새솔마을 어린이 도서관"),
    ("지실마을 키움 작은 도서관", "지실마을 키움 작은도서관"),
    ("지실 마을 키움 작은 도서관", "지실마을 키움 작은도서관"),
    ("테스트 도서관 ", "테스트 도서관"),
    ("고실마을\u200b 작은도서관", "고실마을 작은도서관"),
])
def test_place_name_variants_fail_with_hint(work, cfg, form, bad, hint):
    """기관명은 주관식이지만 known_values와 정확히 일치해야 하고, 틀리면 가까운 표기를 알려 준다."""
    x = write_xlsx(form, work / "a.xlsx", {**INFO, "장소": bad}, ROWS)
    probs = _problems(x, cfg)
    assert len(probs) == 1, probs
    assert probs[0].startswith("[수업정보] '장소'") and f"비슷한 값: {hint!r}" in probs[0]


def test_free_text_without_known_values_is_not_checked(work, cfg, form):
    rows = [["1", "여자", None, None, " 아무 말 "]]
    assert preprocess.build(write_xlsx(form, work / "a.xlsx", INFO, rows), cfg).respondents[0].answers["의견"] == " 아무 말 "


def test_choice_hint(work, cfg, form):
    x = write_xlsx(form, work / "a.xlsx", {**INFO, "지역": "광주"}, ROWS)
    assert "비슷한 값: '⑤ 광주'" in _problems(x, cfg)[0]


def test_humanize_rejects_bad_kinds(work, form):
    src = synthetic.randomize(form, work / "r.xlsx", n=3, seed=1)
    with pytest.raises(ValueError):
        synthetic.humanize(src, work / "b.xlsx", form, seed=1, kinds=["없는 유형"])
    with pytest.raises(ValueError):
        synthetic.humanize(src, work / "b.xlsx", form, seed=1, kinds=["머리글 오타", "뒤 공백"])


def test_synthetic_sheet_alone_flags_file(work, cfg, form):
    """row_id를 실제처럼 바꿔도 숨김 시트 표시가 있으면 합성으로 본다."""
    x = synthetic.randomize(form, work / "r.xlsx", n=3, seed=1)
    wb = load_workbook(x)
    for i, row in enumerate(wb["참가자"].iter_rows(min_row=2), start=1):
        row[0].value = str(i)
    wb.save(x)
    assert preprocess.build(x, cfg).synthetic


def test_synthetic_rows_pasted_into_real_file_are_flagged(work, cfg, form):
    x = write_xlsx(form, work / "입력자료" / "a.xlsx", INFO, ROWS + [["합성-1", "여자", None, None, None]])
    assert preprocess.build(x, cfg).synthetic


def test_humanize_refuses_real_files(work, form):
    x = write_xlsx(form, work / "입력자료" / "a.xlsx", INFO, ROWS)
    with pytest.raises(ValueError):
        synthetic.humanize(x, work / "b.xlsx", form, seed=1)
