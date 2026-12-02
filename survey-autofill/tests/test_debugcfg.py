"""편집 레이어 debug.yaml과 humanizer 조절 인자."""

from collections import Counter

import pytest
import yaml

from src import debugcfg, synthetic

from conftest import ROOT


def test_committed_debug_yaml_is_valid(form):
    st = debugcfg.load(ROOT / "debug.yaml")
    assert "머리글 오타" not in st.active_kinds()
    assert set(st.active_kinds()) == set(synthetic.DEFAULT_KINDS)
    assert debugcfg.check_fields(st, form) == []


def test_committed_debug_yaml_has_no_answer_distribution_knobs():
    """randomizer는 균등 선택만. 응답 분포를 조절하는 설정 항목을 두지 않는다(CLAUDE.md 원칙 4)."""
    raw = yaml.safe_load((ROOT / "debug.yaml").read_text(encoding="utf-8"))
    assert set(raw["randomizer"]) == {"n", "seed"}


def test_missing_file_gives_defaults(tmp_path):
    assert debugcfg.load(tmp_path / "없음.yaml") == debugcfg.DebugSettings()


def _err(tmp_path, data) -> str:
    p = tmp_path / "d.yaml"
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    with pytest.raises(debugcfg.DebugConfigError) as e:
        debugcfg.load(p)
    return "\n".join(e.value.problems)


@pytest.mark.parametrize("data, expect", [
    ({"humanizer": {"weights": {"없는 유형": 1}}}, "모르는 유형"),
    ({"humanizer": {"weights": {"뒤 공백": -1}}}, "0 이상"),
    ({"humanizer": {"weights": {"머리글 오타": 1}}}, "섞을 수 없습니다"),
    ({"humanizer": {"weights": {k: 0 for k in synthetic.ALL_KINDS}}}, "하나도 없습니다"),
    ({"humanizer": {"row_density": 1.5}}, "row_density"),
    ({"humanizer": {"sheets": ["안내"]}}, "sheets"),
    ({"humanizer": {"sheets": []}}, "sheets"),
    ({"randomizer": {"n": 0}}, "randomizer.n"),
    ({"randomizer": {"distribution": {"만족1": [0.5, 0.5]}}}, "모르는 항목"),
    ({"test": {"seeds": "많이"}}, "test.seeds"),
    ({"extra": 1}, "모르는 항목"),
])
def test_bad_settings_are_rejected(tmp_path, data, expect):
    assert expect in _err(tmp_path, data)


def test_unknown_field_in_settings(tmp_path, form):
    st = debugcfg.DebugSettings(fields=["성별", "없는문항"])
    assert debugcfg.check_fields(st, form) == ["humanizer.fields: 폼 '성인'에 없는 문항 '없는문항'"]


def test_row_density():
    assert debugcfg.DebugSettings(row_density=0.25).mistake_count(20) == 5
    assert debugcfg.DebugSettings(row_density=0.01).mistake_count(20) == 1
    assert debugcfg.DebugSettings(count=7).mistake_count(20) == 7


def _many(work, form, seeds=30, **kw):
    kinds = Counter()
    keys, sheets = set(), set()
    for seed in range(seeds):
        src = synthetic.randomize(form, work / "r.xlsx", n=10, seed=seed)
        for m in synthetic.humanize(src, work / "b.xlsx", form, seed=seed, count=4, **kw):
            kinds[m.kind.split(":")[0]] += 1
            keys.add(m.key)
            sheets.add(m.sheet)
    return kinds, keys, sheets


def test_weight_zero_excludes_kind(work, form):
    kinds, _, _ = _many(work, form, weights={"뒤 공백": 0, "row_id 중복": 0})
    assert kinds and "뒤 공백" not in kinds and "row_id 중복" not in kinds


def test_weights_shift_the_mix(work, form):
    kinds, _, _ = _many(work, form, weights={"끝에 마침표": 50})
    assert kinds["끝에 마침표"] > sum(kinds.values()) / 2


def test_fields_filter(work, form):
    _, keys, _ = _many(work, form, fields=["성별"])
    assert keys <= {"성별", "row_id"} and "성별" in keys


def test_sheet_filter(work, form):
    _, keys, sheets = _many(work, form, seeds=10, sheets=("수업정보",))
    assert sheets == {"수업정보"}
    _, _, sheets = _many(work, form, seeds=10, sheets=("참가자",))
    assert sheets == {"참가자"}


def test_cli_reads_debug_yaml(cli, offline_cfg_path, work):
    d = work / "debug.yaml"
    d.write_text(yaml.safe_dump({
        "randomizer": {"n": 6, "seed": 4},
        "humanizer": {"row_density": 0.5, "weights": {"앞 공백": 1, **{k: 0 for k in synthetic.ALL_KINDS if k != "앞 공백"}}},
    }, allow_unicode=True), encoding="utf-8")
    r = cli(offline_cfg_path, "debug-data", "성인", "--humanize", "--debug-config", d)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "응답자 6명" in r.stdout and "입력 실수 3개" in r.stdout
    assert r.stdout.count(": 앞 공백 (") == 3
    assert (work / "입력자료" / "_합성_성인_s4_실수3.xlsx").exists()

    d.write_text("humanizer:\n  weights:\n    없는것: 1\n", encoding="utf-8")
    r = cli(offline_cfg_path, "debug-data", "성인", "--humanize", "--debug-config", d)
    assert r.returncode == 1 and "설정 오류" in r.stdout
