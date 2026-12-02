"""config.yaml 로드와 스키마 완성도·일관성 검사. 네트워크를 쓰지 않는다."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

SOURCES = ("수업정보", "참가자")
TYPES = ("choice", "text")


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

    @property
    def allowed(self) -> list[str]:
        """값이 정확히 일치해야 하는 목록. 객관식은 보기, 주관식은 known_values(없으면 빈 목록 = 자유 입력)."""
        return self.options if self.type == "choice" else self.known_values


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


def load(path: Path) -> Config:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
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
            )
            for d in (f.get("fields") or [])
        ]
        pages = [[str(k) for k in (p or [])] for p in (f.get("pages") or [])]
        forms[name] = Form(name=name, form_id=str(f.get("form_id")), pages=pages, fields=fields)
    return Config(run=raw.get("run") or {}, ui=raw.get("ui") or {}, forms=forms, raw=raw)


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
        if f.type == "choice":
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
            if f.type != "choice" or f.default not in f.options:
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
