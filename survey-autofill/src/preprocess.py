"""엑셀 → 응답자별 완성 답안 + 검증. 네트워크를 쓰지 않는다.

여기서는 엑셀에 적힌 값과 config의 리커트 기본값만 쓴다. 값을 만들어 내거나 추정하지 않는다.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from . import schema

SHEET_INFO = "수업정보"
SHEET_PEOPLE = "참가자"
FORM_KEY = "폼종류"
ROW_ID = "row_id"
SYNTHETIC_SHEET = "_합성데이터"  # 디버깅용 합성 파일 표시 (src/synthetic.py)
SYNTHETIC_ROW_PREFIX = "합성-"


class ValidationFailed(Exception):
    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("\n".join(problems))


@dataclass
class Respondent:
    row_id: str
    excel_row: int
    answers: dict[str, str | None]  # 문항 key → 값 (선택 문항 미응답은 None)


@dataclass
class Batch:
    file: Path
    form: schema.Form
    respondents: list[Respondent]
    synthetic: bool = False  # 디버깅용 합성 데이터면 True. 실제 폼에 제출할 수 없다.


def _cell(v: Any) -> str | None:
    """엑셀 셀 값을 문자열로. 빈칸은 None. 공백은 지우지 않는다(정확 일치 검사에서 걸리게)."""
    if v is None:
        return None
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v)
    return None if s == "" else s


def read_form_name(path: Path) -> str:
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        if SHEET_INFO not in wb.sheetnames:
            raise ValidationFailed([f"'{SHEET_INFO}' 시트가 없습니다."])
        for row in wb[SHEET_INFO].iter_rows(min_row=2, values_only=True):
            if row and _cell(row[0]) == FORM_KEY:
                name = _cell(row[1] if len(row) > 1 else None)
                if not name:
                    raise ValidationFailed([f"'{SHEET_INFO}' 시트의 '{FORM_KEY}' 값이 비어 있습니다."])
                return name
        raise ValidationFailed([f"'{SHEET_INFO}' 시트에 '{FORM_KEY}' 항목이 없습니다."])
    finally:
        wb.close()


def build(path: Path, cfg: schema.Config, *, need_ui: bool = False) -> Batch:
    """엑셀을 읽어 완성 답안을 만들고 검증한다. 하나라도 문제가 있으면 ValidationFailed."""
    form = schema.validate_form(cfg, read_form_name(path), need_ui=need_ui)
    wb = load_workbook(path, read_only=True, data_only=True)
    problems: list[str] = []
    synthetic = SYNTHETIC_SHEET in wb.sheetnames
    try:
        if SHEET_PEOPLE not in wb.sheetnames:
            raise ValidationFailed([f"'{SHEET_PEOPLE}' 시트가 없습니다."])

        # 1. 수업정보 (공통값)
        info_fields = {f.key: f for f in form.by_source("수업정보")}
        common: dict[str, str | None] = {}
        for i, row in enumerate(wb[SHEET_INFO].iter_rows(min_row=2, values_only=True), start=2):
            key = _cell(row[0]) if row else None
            val = _cell(row[1]) if row and len(row) > 1 else None
            if key is None:
                if val is not None:
                    problems.append(f"[{SHEET_INFO} {i}행] 항목 이름 없이 값만 있습니다: '{val}'")
                continue
            if key == FORM_KEY:
                continue
            if key not in info_fields:
                problems.append(f"[{SHEET_INFO} {i}행] config에 없는 항목 '{key}'")
                continue
            if key in common:
                problems.append(f"[{SHEET_INFO} {i}행] 항목 '{key}'이(가) 두 번 나옵니다.")
            common[key] = val
        for key in info_fields:
            common.setdefault(key, None)

        # 2. 참가자
        rows = wb[SHEET_PEOPLE].iter_rows(values_only=True)
        header = [_cell(h) for h in next(rows, ())]
        while header and header[-1] is None:
            header.pop()
        people_fields = {f.key: f for f in form.by_source("참가자")}
        if not header or header[0] != ROW_ID:
            problems.append(f"[{SHEET_PEOPLE}] 첫 열 머리글은 '{ROW_ID}'여야 합니다.")
        for h in header[1:]:
            if h is None:
                problems.append(f"[{SHEET_PEOPLE}] 머리글에 빈 칸이 있습니다.")
            elif h not in people_fields:
                problems.append(f"[{SHEET_PEOPLE}] config에 없는 머리글 '{h}'")
        for k in people_fields:
            if k not in header:
                problems.append(f"[{SHEET_PEOPLE}] 머리글 '{k}' 열이 없습니다.")
        if problems:
            raise ValidationFailed(problems)

        respondents: list[Respondent] = []
        seen: dict[str, int] = {}
        for excel_row, row in enumerate(rows, start=2):
            vals = [_cell(v) for v in row][: len(header)]
            vals += [None] * (len(header) - len(vals))
            if all(v is None for v in vals):
                continue  # 빈 행
            rid = vals[0]
            where = f"[{SHEET_PEOPLE} {excel_row}행]"
            if rid is None:
                problems.append(f"{where} row_id가 비어 있습니다.")
                continue
            if rid in seen:
                problems.append(f"{where} row_id '{rid}'이(가) {seen[rid]}행과 중복됩니다.")
                continue
            seen[rid] = excel_row

            # 공통값 + 리커트 기본값 → 행의 예외 응답으로 덮어쓰기
            answers: dict[str, str | None] = dict(common)
            for k, f in people_fields.items():
                answers[k] = f.default
            for h, v in zip(header[1:], vals[1:]):
                if v is not None:
                    answers[h] = v
            respondents.append(Respondent(row_id=rid, excel_row=excel_row, answers=answers))

        if not respondents and not problems:
            problems.append(f"[{SHEET_PEOPLE}] 응답자 행이 없습니다.")

        # 3. 검증 (공통값은 한 번만, 참가자 값은 행마다)
        problems += _check_values(f"[{SHEET_INFO}]", info_fields.values(), common)
        for r in respondents:
            where = f"[{SHEET_PEOPLE} {r.excel_row}행, row_id {r.row_id}]"
            problems += _check_values(where, people_fields.values(), r.answers)
    finally:
        wb.close()

    if problems:
        raise ValidationFailed(problems)
    # 합성 row_id가 실제 파일에 섞여 들어온 경우도 합성으로 본다
    synthetic = synthetic or any(r.row_id.startswith(SYNTHETIC_ROW_PREFIX) for r in respondents)
    return Batch(file=path, form=form, respondents=respondents, synthetic=synthetic)


def _check_values(where: str, fields, answers: dict[str, str | None]) -> list[str]:
    out: list[str] = []
    for f in fields:
        v = answers.get(f.key)
        if v is None:
            if f.required:
                out.append(f"{where} 필수 문항 '{f.key}'이(가) 비어 있습니다.")
            continue
        if f.allowed and v not in f.allowed:
            what = "보기" if f.type == "choice" else "허용 목록(known_values)"
            hint = suggest(v, f.allowed)
            out.append(f"{where} '{f.key}' 값 {v!r}이(가) {what}과 정확히 일치하지 않습니다."
                       + (f" 비슷한 값: {hint!r}" if hint else ""))
    return out


_INVISIBLE = re.compile(r"[\s\u200b\u200c\u200d\ufeff]+")


def _loose(s: str) -> str:
    """제안용 느슨한 비교 키: 모든 공백·보이지 않는 문자, '작은', 끝 마침표를 지운다. 검증에는 쓰지 않는다."""
    return _INVISIBLE.sub("", s).replace("작은", "").rstrip(".")


def suggest(value: str, allowed: list[str]) -> str | None:
    """틀린 값에 가장 가까운 허용 값. 사람에게 보여 주는 힌트일 뿐, 자동으로 고치지 않는다."""
    key = _loose(value)
    same = [a for a in allowed if _loose(a) == key]
    if len(same) == 1:
        return same[0]
    close = difflib.get_close_matches(key, [_loose(a) for a in allowed], n=1, cutoff=0.6)
    if close:
        return next(a for a in allowed if _loose(a) == close[0])
    return None
