import copy

import pytest
import yaml

from src import schema

from conftest import ROOT


def test_committed_config_refuses_until_filled():
    """저장소의 config.yaml은 실제 스키마를 채우기 전까지 실행을 거부해야 한다."""
    cfg = schema.load(ROOT / "config.yaml")
    for name in cfg.forms:
        with pytest.raises(schema.SchemaError) as e:
            schema.validate_form(cfg, name, need_ui=True)
        assert "TODO" in e.value.problems[0]


def test_todo_anywhere_is_refused(offline_cfg_path):
    """다른 항목이 모두 정상이어도 TODO가 하나라도 남아 있으면 거부한다."""
    msg = _broken(offline_cfg_path, lambda f: f["fields"][2].update(question="성별은? TODO"))
    assert "TODO" in msg and "fields[2].question" in msg


def test_test_config_is_valid(form):
    assert [f.key for f in form.fields][:3] == ["장소", "지역", "성별"]


def _broken(offline_cfg_path, mutate):
    raw = yaml.safe_load(offline_cfg_path.read_text(encoding="utf-8"))
    mutate(raw["forms"]["성인"])
    offline_cfg_path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    with pytest.raises(schema.SchemaError) as e:
        schema.validate_form(schema.load(offline_cfg_path), "성인", need_ui=True)
    return "\n".join(e.value.problems)


@pytest.mark.parametrize("mutate, expect", [
    (lambda f: f["fields"][3].update(default="아주 그렇다"), "default"),
    (lambda f: f["pages"][1].remove("의견"), "어느 페이지에도 없습니다"),
    (lambda f: f["pages"][0].append("없는문항"), "정의되지 않은 문항"),
    (lambda f: f["fields"][2].update(options=["남자", "남자"]), "중복 보기"),
    (lambda f: f["fields"][0].update(source="참가자", default="x"), "default"),
    (lambda f: f["fields"][1].update(key="장소"), "중복"),
    (lambda f: f["fields"][2].update(type="multi"), "type"),
    (lambda f: f["fields"][2].update(known_values=["남자"]), "known_values는 주관식"),
    (lambda f: f["fields"][0].update(known_values=["a", "a"]), "known_values에 중복"),
])
def test_schema_problems(offline_cfg_path, mutate, expect):
    assert expect in _broken(offline_cfg_path, mutate)


def test_unknown_form(cfg):
    with pytest.raises(schema.SchemaError):
        schema.validate_form(cfg, "청소년", need_ui=False)
