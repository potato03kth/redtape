"""config.yaml 로드와 스키마 완성도·일관성 검사. 네트워크를 쓰지 않는다."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

SOURCES = ("수업정보", "참가자")
TYPES = ("choice", "checkbox", "text")  # checkbox: 화면은 여러 개 선택이지만 이 도구는 하나만 고른다
LOCAL_FILE = "local.yaml"               # git에 올리지 않는 로컬 값(예: 프로그램명). config.yaml 옆에 둔다
_PLACEHOLDER = re.compile(r"\{([^{}\s]+)\}")


class SchemaError(Exception):
    """config.yaml이 미완성이거나 앞뒤가 맞지 않는다. problems에 사람이 읽을 목록."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("\n".join(problems))


@dataclass
class Field:
    key: str
    uuid: str
    question: str
    type: str
    source: str
    required: bool
    options: list[str] = field(default_factory=list)
    default: str | None = None
    known_values: list[str] = field(default_factory=list)  # 주관식 허용 목록(예: 기관명). 비면 검사 안 함
    custom_input: bool = False  # 화면에 '직접 입력' 보기가 더 있음. 이 도구는 그 보기를 쓰지 않는다

    @property
    def is_choice(self) -> bool:
        return self.type in ("choice", "checkbox")

    @property
    def allowed(self) -> list[str]:
        """값이 정확히 일치해야 하는 목록. 객관식은 보기, 주관식은 known_values(없으면 빈 목록 = 자유 입력)."""
        return self.options if self.is_choice else self.known_values


@dataclass
class Form:
    name: str
    form_id: str
    pages: list[list[str]]
    fields: list[Field]

    def field(self, key: str) -> Field:
        for f in self.fields:
            if f.key == key:
                return f
        raise KeyError(key)

    def by_source(self, source: str) -> list[Field]:
        return [f for f in self.fields if f.source == source]


@dataclass
class Config:
    run: dict[str, Any]
    ui: dict[str, Any]
    forms: dict[str, Form]
    raw: dict[str, Any]
    local_path: Path | None = None


def _todo_paths(node: Any, path: str = "") -> list[str]:
    """값 어디든 'TODO'가 들어간 위치를 모은다."""
    out: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            out += _todo_paths(v, f"{path}.{k}" if path else str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            out += _todo_paths(v, f"{path}[{i}]")
    elif isinstance(node, str) and "TODO" in node:
        out.append(path)
    return out


def _substitute(node: Any, values: dict[str, str]) -> Any:
    """문자열 안의 {이름}을 로컬 값으로 바꾼다. 값이 없는 {이름}은 그대로 두어 validate_form이 잡는다."""
    if isinstance(node, dict):
        return {k: _substitute(v, values) for k, v in node.items()}
    if isinstance(node, list):
        return [_substitute(v, values) for v in node]
    if isinstance(node, str):
        return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), node)
    return node


def _missing_placeholders(node: Any) -> set[str]:
    if isinstance(node, dict):
        return set().union(*(_missing_placeholders(v) for v in node.values())) if node else set()
    if isinstance(node, list):
        return set().union(*(_missing_placeholders(v) for v in node)) if node else set()
    if isinstance(node, str):
        return set(_PLACEHOLDER.findall(node))
    return set()


def load(path: Path, local_values: dict[str, str] | None = None) -> Config:
    """config.yaml을 읽는다. 문항·보기의 {이름}은 옆의 local.yaml(또는 local_values) 값으로 채운다."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    local_path = path.parent / LOCAL_FILE
    if local_values is None:
        local_values = {}
        if local_path.exists():
            loaded = yaml.safe_load(local_path.read_text(encoding="utf-8")) or {}
            local_values = {str(k): str(v) for k, v in loaded.items() if v is not None}
    raw["forms"] = _substitute(raw.get("forms") or {}, local_values)
    forms: dict[str, Form] = {}
    for name, f in (raw.get("forms") or {}).items():
        fields = [
            Field(
                key=str(d.get("key")),
                uuid=str(d.get("uuid")),
                question=str(d.get("question")),
                type=str(d.get("type")),
                source=str(d.get("source")),
                required=d.get("required") is True,
                options=[str(o) for o in (d.get("options") or [])],
                default=None if d.get("default") is None else str(d.get("default")),
                known_values=[str(o) for o in (d.get("known_values") or [])],
                custom_input=d.get("custom_input") is True,
            )
            for d in (f.get("fields") or [])
        ]
        pages = [[str(k) for k in (p or [])] for p in (f.get("pages") or [])]
        forms[name] = Form(name=name, form_id=str(f.get("form_id")), pages=pages, fields=fields)
    return Config(run=raw.get("run") or {}, ui=raw.get("ui") or {}, forms=forms, raw=raw, local_path=local_path)


def validate_form(cfg: Config, form_name: str, *, need_ui: bool) -> Form:
    """폼 정의가 실행 가능한 상태인지 확인한다. 아니면 SchemaError."""
    if form_name not in cfg.forms:
        raise SchemaError([f"config.yaml에 폼 '{form_name}'이(가) 없습니다. 가능한 값: {', '.join(cfg.forms)}"])
    form = cfg.forms[form_name]
    problems: list[str] = []

    todos = _todo_paths(cfg.raw["forms"][form_name], f"forms.{form_name}")
    if need_ui:
        todos += _todo_paths(cfg.raw.get("ui") or {}, "ui")
    if todos:
        problems.append("config.yaml에 아직 채우지 않은 TODO가 있습니다 (HAR의 GET /v/{formId} 응답에서 채워야 함):")
        for p in todos:
            m = re.match(rf"forms\.{re.escape(form_name)}\.fields\[(\d+)\]", p)
            if m:
                key = cfg.raw["forms"][form_name]["fields"][int(m.group(1))].get("key")
                p = f"{p}  (문항 {key})"
            problems.append(f"  - {p}")
        raise SchemaError(problems)

    missing = sorted(_missing_placeholders(cfg.raw["forms"][form_name]))
    if missing:
        where = cfg.local_path or LOCAL_FILE
        problems.append(f"문항에 쓰인 로컬 값이 없습니다: {', '.join(missing)}")
        problems.append(f"  {where} 파일을 만들고 아래처럼 적으세요 (이 파일은 git에 올라가지 않습니다):")
        problems += [f'    {name}: "..."' for name in missing]
        raise SchemaError(problems)

    keys = [f.key for f in form.fields]
    for k in {k for k in keys if keys.count(k) > 1}:
        problems.append(f"문항 key '{k}'이(가) 중복됩니다.")
    uuids = [f.uuid for f in form.fields]
    for u in {u for u in uuids if uuids.count(u) > 1}:
        problems.append(f"uuid '{u}'이(가) 중복됩니다.")

    for f in form.fields:
        where = f"문항 '{f.key}'"
        if f.key == "row_id":
            problems.append(f"{where}: key 'row_id'는 예약어입니다.")
        if f.type not in TYPES:
            problems.append(f"{where}: type은 {TYPES} 중 하나여야 합니다 (현재 '{f.type}').")
        if f.source not in SOURCES:
            problems.append(f"{where}: source는 {SOURCES} 중 하나여야 합니다 (현재 '{f.source}').")
        if f.is_choice:
            if not f.options:
                problems.append(f"{where}: 객관식인데 options가 비어 있습니다.")
            if len(set(f.options)) != len(f.options):
                problems.append(f"{where}: options에 중복 보기가 있습니다.")
        elif f.options:
            problems.append(f"{where}: 주관식인데 options가 있습니다.")
        if f.known_values:
            if f.type != "text":
                problems.append(f"{where}: known_values는 주관식(text)에만 씁니다. 객관식은 options.")
            if len(set(f.known_values)) != len(f.known_values):
                problems.append(f"{where}: known_values에 중복 값이 있습니다.")
        if f.default is not None:
            if f.source != "참가자":
                problems.append(f"{where}: default는 참가자 문항에만 씁니다.")
            if not f.is_choice or f.default not in f.options:
                problems.append(f"{where}: default '{f.default}'이(가) options에 없습니다.")

    paged = [k for p in form.pages for k in p]
    for k in paged:
        if k not in keys:
            problems.append(f"pages에 정의되지 않은 문항 '{k}'이(가) 있습니다.")
    for k in {k for k in paged if paged.count(k) > 1}:
        problems.append(f"pages에 문항 '{k}'이(가) 두 번 나옵니다.")
    for k in keys:
        if k not in paged:
            problems.append(f"문항 '{k}'이(가) 어느 페이지에도 없습니다.")

    if problems:
        raise SchemaError(problems)
    return form
