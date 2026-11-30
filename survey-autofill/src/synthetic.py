"""디버깅 전용 합성 데이터. 실제 제출에는 쓸 수 없다.

- randomizer: config의 화이트리스트 안에서 무작위로 고른 가짜 응답자 엑셀을 만든다.
  브라우저 흐름(dry-run, 로컬 가짜 폼)과 템플릿·검증을 실전 데이터 없이 돌려 보는 용도.
- humanizer: 사람이 엑셀에 낼 법한 입력 실수(앞뒤 공백, 번호 기호 빠뜨림, 필수칸 비움, row_id 중복 등)를
  일부러 넣는다. check가 그 실수를 빠짐없이 잡는지 확인하는 용도.

합성 파일에는 숨김 시트 `_합성데이터`가 붙고 row_id가 `합성-`으로 시작한다.
preprocess가 이 표시를 읽어 Batch.synthetic을 켜고, submit은 합성 데이터를 로컬 주소 외에는 제출하지 않는다.
표시를 지우거나 우회하는 코드를 추가하지 않는다.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook

from . import schema, template
from .preprocess import SHEET_INFO, SHEET_PEOPLE
from .preprocess import SYNTHETIC_ROW_PREFIX as ROW_PREFIX
from .preprocess import SYNTHETIC_SHEET as MARKER_SHEET



@dataclass
class Mistake:
    """humanizer가 넣은 실수 하나. check가 잡아야 하는 위치."""
    sheet: str
    row: int        # 엑셀 행 번호
    key: str        # 문항 key 또는 row_id
    kind: str
    value: str | None


def _mark(wb, note: str) -> None:
    ws = wb.create_sheet(MARKER_SHEET)
    ws.sheet_state = "hidden"
    ws["A1"] = "이 파일은 디버깅용 합성 데이터입니다. 실제 응답이 아니며 실제 폼에 제출할 수 없습니다."
    ws["A2"] = note


def randomize(form: schema.Form, out: Path, *, n: int, seed: int) -> Path:
    """화이트리스트 안에서 무작위로 고른 합성 응답자 n명짜리 엑셀을 만든다."""
    rng = random.Random(seed)
    template.build(form, out)
    wb = load_workbook(out)
    info = wb[SHEET_INFO]
    for row in info.iter_rows(min_row=3):
        f = form.field(str(row[0].value))
        row[1].value = rng.choice(f.options) if f.type == "choice" else f"합성 텍스트 {f.key}"
    people = wb[SHEET_PEOPLE]
    for i in range(1, n + 1):
        vals: list[str | None] = [f"{ROW_PREFIX}{i}"]
        for f in form.by_source("참가자"):
            if f.type == "text":
                vals.append(rng.choice([None, f"합성 답변 {i}"]) if not f.required else f"합성 답변 {i}")
            elif f.default is not None:
                vals.append(rng.choice([None, None, None, *f.options]))  # 대부분 빈칸 = 기본값
            else:
                vals.append(rng.choice(f.options))
        people.append(vals)
    _mark(wb, f"randomizer seed={seed} n={n}")
    wb.save(out)
    return out


def _variants(value: str) -> list[tuple[str, str]]:
    """보기 문자열에 사람이 낼 법한 실수를 적용한 (종류, 값) 목록."""
    out = [("뒤 공백", value + " "), ("앞 공백", " " + value)]
    if value and value[0] in "①②③④⑤⑥⑦⑧⑨⑩":
        out.append(("번호 기호 빠뜨림", value[1:].lstrip()))
    if " " in value:
        out.append(("띄어쓰기 빠뜨림", value.replace(" ", "")))
    return out


def humanize(src: Path, out: Path, form: schema.Form, *, seed: int, count: int = 5) -> list[Mistake]:
    """합성 엑셀(src)에 입력 실수를 count개 넣어 out으로 저장하고, 넣은 실수 목록을 돌려준다."""
    rng = random.Random(seed)
    wb = load_workbook(src)
    if MARKER_SHEET not in wb.sheetnames:
        raise ValueError("humanizer는 randomizer가 만든 합성 파일에만 씁니다.")
    people = wb[SHEET_PEOPLE]
    header = [c.value for c in people[1]]
    rows = list(range(2, people.max_row + 1))
    mistakes: list[Mistake] = []
    used: set[tuple[int, str]] = set()

    choice_cols = [(j, form.field(h)) for j, h in enumerate(header) if j and form.field(h).type == "choice"]
    required_cols = [(j, form.field(h)) for j, h in enumerate(header)
                     if j and form.field(h).required and form.field(h).default is None]
    kinds = ["보기 변형"] * 3 + (["필수칸 비움"] if required_cols else []) + (["row_id 중복"] if len(rows) > 1 else [])

    tries = 0
    while len(mistakes) < count and tries < count * 50:
        tries += 1
        kind = rng.choice(kinds)
        r = rng.choice(rows)
        if kind == "row_id 중복":
            # 중복 행은 검증에서 통째로 빠지므로, 다른 실수가 들어간 행과 겹치지 않게 한다
            if r == rows[0] or any(u[0] == r for u in used):
                continue
            dup = people.cell(row=rows[0], column=1).value
            people.cell(row=r, column=1).value = dup
            used.add((r, "row_id"))
            mistakes.append(Mistake(SHEET_PEOPLE, r, "row_id", kind, dup))
            continue
        cols = choice_cols if kind == "보기 변형" else required_cols
        if not cols:
            continue
        j, f = rng.choice(cols)
        if (r, f.key) in used or (r, "row_id") in used:
            continue
        cell = people.cell(row=r, column=j + 1)
        if kind == "필수칸 비움":
            cell.value = None
            mistakes.append(Mistake(SHEET_PEOPLE, r, f.key, kind, None))
        else:
            base = cell.value if cell.value is not None else f.default
            if base is None:
                continue
            sub, bad = rng.choice(_variants(str(base)))
            cell.value = bad
            mistakes.append(Mistake(SHEET_PEOPLE, r, f.key, f"{kind}: {sub}", bad))
        used.add((r, f.key))

    wb[MARKER_SHEET]["A3"] = f"humanizer seed={seed}: " + "; ".join(f"{m.row}행 {m.key} {m.kind}" for m in mistakes)
    wb.save(out)
    return mistakes
