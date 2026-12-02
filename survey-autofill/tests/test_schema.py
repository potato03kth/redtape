import copy

import pytest
import yaml

from src import schema

from conftest import ROOT


def test_committed_adult_form_refuses_until_filled():
    """저장소 config.yaml의 성인 폼은 실제 스키마를 채우기 전까지 실행을 거부해야 한다."""
    cfg = schema.load(ROOT / "config.yaml", local_values={"프로그램명": "테스트 프로그램"})
    with pytest.raises(schema.SchemaError) as e:
        schema.validate_form(cfg, "성인", need_ui=True)
    assert "TODO" in e.value.problems[0]


def test_committed_child_form_is_complete():
    """저장소 config.yaml의 아동 폼(HAR에서 옮긴 것)은 로컬 값만 있으면 그대로 실행 가능해야 한다."""
    cfg = schema.load(ROOT / "config.yaml", local_values={"프로그램명": "테스트 프로그램"})
    form = schema.validate_form(cfg, "아동", need_ui=True)
    assert len(form.fields) == 27 and len(form.pages) == 1
    assert len({f.uuid for f in form.fields}) == 27
    assert form.field("프로그램").type == "checkbox"
    assert form.field("시설유형").custom_input
    assert form.field("지역").options[-1] == " 제주"  # 폼 원문 그대로(앞 공백 포함)
    assert form.field("만족").question == "테스트 프로그램에 만족했나요?"


def test_committed_config_has_no_program_name_and_needs_local_value():
    """프로그램명은 저장소에 적지 않는다. local 값이 없으면 무엇을 적어야 하는지 알려 주고 거부한다."""
    cfg = schema.load(ROOT / "config.yaml", local_values={})
    with pytest.raises(schema.SchemaError) as e:
        schema.validate_form(cfg, "아동", need_ui=False)
    msg = "\n".join(e.value.problems)
    assert "프로그램명" in msg and "local.yaml" in msg


def test_placeholder_is_filled_from_local_yaml(offline_cfg_path):
    form = schema.validate_form(schema.load(offline_cfg_path), "성인", need_ui=True)
    assert form.field("수업").question == "테스트 프로그램에서 참여한 수업을 골라 주세요"
    (offline_cfg_path.parent / "local.yaml").unlink()
    with pytest.raises(schema.SchemaError) as e:
        schema.validate_form(schema.load(offline_cfg_path), "성인", need_ui=True)
    assert "프로그램명" in "\n".join(e.value.problems)


def test_todo_anywhere_is_refused(offline_cfg_path):
    """다른 항목이 모두 정상이어도 TODO가 하나라도 남아 있으면 거부한다."""
    msg = _broken(offline_cfg_path, lambda f: f["fields"][2].update(question="성별은? TODO"))
    assert "TODO" in msg and "fields[2].question" in msg


def test_test_config_is_valid(form):
    assert [f.key for f in form.fields][:3] == ["장소", "지역", "시설유형"]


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
