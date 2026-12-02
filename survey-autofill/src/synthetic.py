"""디버깅 전용 합성 데이터. 실제 제출에는 쓸 수 없다.

- randomizer: config의 화이트리스트 안에서 무작위로 고른 가짜 응답자 엑셀을 만든다.
  브라우저 흐름(dry-run, 로컬 가짜 폼)과 템플릿·검증을 실전 데이터 없이 돌려 보는 용도.
- humanizer: 사람이 엑셀에 낼 법한 입력 실수를 일부러 넣는다. check가 그 실수를 빠짐없이 잡는지 확인하는 용도.
  유형은 ALL_KINDS 참고(공백·보이지 않는 문자·번호 기호·다른 문항 보기·숫자로 적기·필수칸·row_id·수업정보·머리글 등).

합성 파일에는 숨김 시트 `_합성데이터`가 붙고 row_id가 `합성-`으로 시작한다.
preprocess가 이 표시를 읽어 Batch.synthetic을 켜고, submit은 합성 데이터를 로컬 주소 외에는 제출하지 않는다.
표시를 지우거나 우회하는 코드를 추가하지 않는다.
"""

from __future__ import annotations

import random
import re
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
        row[1].value = rng.choice(f.allowed) if f.allowed else f"합성 텍스트 {f.key}"
    people = wb[SHEET_PEOPLE]
    for i in range(1, n + 1):
        vals: list[str | None] = [f"{ROW_PREFIX}{i}"]
        for f in form.by_source("참가자"):
            if f.type == "text" and f.known_values:
                vals.append(rng.choice(f.known_values))
            elif f.type == "text":
                vals.append(rng.choice([None, f"합성 답변 {i}"]) if not f.required else f"합성 답변 {i}")
            elif f.default is not None:
                vals.append(rng.choice([None, None, None, *f.options]))  # 대부분 빈칸 = 기본값
            else:
                vals.append(rng.choice(f.options))
        people.append(vals)
    _mark(wb, f"randomizer seed={seed} n={n}")
    wb.save(out)
    return out


# ---------------------------------------------------------------- humanizer
# 실수 유형. 값 변형은 보기 문자열 하나를 받아 틀린 값을 돌려준다(적용할 수 없으면 None).
VALUE_KINDS: dict[str, "callable"] = {
    "뒤 공백": lambda v: v + " ",
    "앞 공백": lambda v: " " + v,
    "전각 공백": lambda v: v.replace(" ", "\u3000", 1) if " " in v else v + "\u3000",
    "NBSP 공백": lambda v: v.replace(" ", "\u00a0", 1) if " " in v else None,  # 웹에서 복사·붙여넣기
    "보이지 않는 문자": lambda v: v[:1] + "\u200b" + v[1:],                     # 폭 없는 공백
    "띄어쓰기 빠뜨림": lambda v: v.replace(" ", "") if " " in v else None,
    "띄어쓰기 추가": lambda v: v[:1] + " " + v[1:] if len(v) > 1 and v[1] != " " else None,
    "번호 기호 빠뜨림": lambda v: v[1:].lstrip() if v[:1] in CIRCLED else None,
    "번호를 숫자로": lambda v: f"{CIRCLED.index(v[0]) + 1}{v[1:]}" if v[:1] in CIRCLED else None,
    "끝에 마침표": lambda v: v + ".",
    "줄바꿈 포함": lambda v: v.replace(" ", "\n", 1) if " " in v else v + "\n",
    # 기관명 표기 변형: 실제로 가장 잦은 실수 (지실마을 ↔ 지실 마을, 작은도서관 ↔ 도서관 등)
    "붙은 단어 띄어 씀": lambda v: _split_suffix(v),
    "한 곳 붙여 씀": lambda v: v[:v.rindex(" ")] + v[v.rindex(" ") + 1:] if " " in v else None,
    "작은 빠뜨림": lambda v: _drop_small(v),
    "작은 넣기": lambda v: v.replace("도서관", "작은도서관", 1) if "도서관" in v and "작은" not in v else None,
    "단어 생략": lambda v: " ".join(w for i, w in enumerate(v.split()) if i != 1) if len(v.split()) >= 3 else None,
}
NAME_KINDS = ("붙은 단어 띄어 씀", "한 곳 붙여 씀", "작은 빠뜨림", "작은 넣기", "단어 생략")
_SUFFIXES = ("작은도서관", "도서관", "마을", "센터", "회관", "학교", "아파트")


def _split_suffix(v: str) -> str | None:
    """붙여 쓴 단어 하나를 띄어 쓴다: '지실마을' → '지실 마을', '작은도서관' → '작은 도서관'."""
    words = v.split(" ")
    for i, w in enumerate(words):
        if w == "작은도서관":
            words[i] = "작은 도서관"
            return " ".join(words)
        for suf in _SUFFIXES[1:]:
            if w.endswith(suf) and len(w) > len(suf):
                words[i] = w[: -len(suf)] + " " + suf
                return " ".join(words)
    return None


def _drop_small(v: str) -> str | None:
    if "작은" not in v:
        return None
    out = re.sub(r"\s*작은\s*", " ", v).strip()
    return out or None
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮"
# 값 변형 외의 유형
CELL_KINDS = ("다른 문항 보기", "보기 번호만 적음", "필수칸 비움")
ROW_KINDS = ("row_id 중복", "row_id 비움")          # 행 전체가 검증에서 빠지므로 그 행에는 다른 실수를 넣지 않는다
INFO_KINDS = ("공통값 변형", "공통값 비움")          # 수업정보 시트
SOLO_KINDS = ("머리글 오타",)                       # 머리글이 틀리면 행 검증 전에 멈추므로 단독으로만 쓴다
ALL_KINDS = (*VALUE_KINDS, *CELL_KINDS, *ROW_KINDS, *INFO_KINDS, *SOLO_KINDS)
DEFAULT_KINDS = tuple(k for k in ALL_KINDS if k not in SOLO_KINDS)


def humanize(src: Path, out: Path, form: schema.Form, *, seed: int, count: int = 5,
             kinds: tuple[str, ...] | list[str] | None = None,
             weights: dict[str, float] | None = None,
             fields: list[str] | None = None,
             sheets: tuple[str, ...] = (SHEET_PEOPLE, SHEET_INFO)) -> list[Mistake]:
    """합성 엑셀(src)에 사람이 낼 법한 입력 실수를 count개 넣어 out으로 저장하고, 넣은 실수 목록을 돌려준다.

    kinds   쓸 유형 (기본: 머리글 오타를 뺀 전부)
    weights 유형별 뽑힐 비율. 없는 유형은 1. 0이면 쓰지 않음
    fields  실수를 넣을 문항 key (기본: 전부). row_id 유형은 문항과 무관
    sheets  실수를 넣을 시트
    check가 돌려준 문제 목록에 각 Mistake의 (시트, 행, key)가 모두 나와야 한다.
    """
    weights = weights or {}
    kinds = tuple(k for k in (kinds or DEFAULT_KINDS) if weights.get(k, 1) > 0)
    if not kinds:
        raise ValueError("가중치가 0보다 큰 실수 유형이 없습니다.")
    unknown = [k for k in kinds if k not in ALL_KINDS]
    if unknown:
        raise ValueError(f"모르는 실수 유형: {unknown}. 가능한 값: {', '.join(ALL_KINDS)}")
    if any(k in SOLO_KINDS for k in kinds) and len(kinds) > 1:
        raise ValueError("'머리글 오타'는 다른 유형과 섞지 않고 단독으로만 씁니다.")

    rng = random.Random(seed)
    wb = load_workbook(src)
    if MARKER_SHEET not in wb.sheetnames:
        raise ValueError("humanizer는 randomizer가 만든 합성 파일에만 씁니다.")
    people, info = wb[SHEET_PEOPLE], wb[SHEET_INFO]
    header = [c.value for c in people[1]]
    rows = list(range(2, people.max_row + 1))
    pcols = {j: form.field(h) for j, h in enumerate(header) if j and (not fields or h in fields)}
    allow_people, allow_info = SHEET_PEOPLE in sheets, SHEET_INFO in sheets
    info_rows = [row for row in info.iter_rows(min_row=3) if not fields or row[0].value in fields]
    kind_weights = [weights.get(k, 1) for k in kinds]
    mistakes: list[Mistake] = []
    used: set[tuple[int, str]] = set()   # (행, key)
    whole_rows: set[int] = set()         # row_id 실수가 들어간 행
    info_used: set[str] = set()

    if kinds == SOLO_KINDS:
        if not pcols:
            raise ValueError("머리글 오타를 넣을 참가자 문항이 없습니다 (fields 설정 확인).")
        j = rng.choice(list(pcols))
        bad = VALUE_KINDS["띄어쓰기 추가"](header[j]) or header[j] + " "
        people.cell(row=1, column=j + 1).value = bad
        mistakes.append(Mistake(SHEET_PEOPLE, 1, header[j], "머리글 오타", bad))
        count = 0

    def value_of(r: int, j: int) -> str | None:
        v = people.cell(row=r, column=j + 1).value
        return str(v) if v is not None else pcols[j].default

    tries = 0
    while len(mistakes) < count and tries < count * 100:
        tries += 1
        kind = rng.choices(kinds, weights=kind_weights)[0]

        # 값 변형은 참가자 칸뿐 아니라 수업정보 공통값에도 생긴다
        if kind in INFO_KINDS:
            on_info = True
        elif kind in VALUE_KINDS:
            on_info = not allow_people or (allow_info and rng.random() < 0.3)
        else:
            on_info = False
        if (on_info and not allow_info) or (not on_info and not allow_people):
            continue
        if on_info:
            cells = [row for row in info_rows if row[0].value not in info_used]
            if not cells:
                continue
            row = rng.choice(cells)
            f = form.field(str(row[0].value))
            if kind == "공통값 비움":
                if not f.required:
                    continue
                bad = None
            else:
                if not f.allowed or row[1].value is None:
                    continue
                sub = kind if kind in VALUE_KINDS else rng.choice(list(VALUE_KINDS))
                bad = VALUE_KINDS[sub](str(row[1].value))
                if bad is None or bad in f.allowed:
                    continue
                if kind not in VALUE_KINDS:
                    kind = f"공통값 변형: {sub}"
            row[1].value = bad
            info_used.add(f.key)
            mistakes.append(Mistake(SHEET_INFO, row[0].row, f.key, kind, bad))
            continue

        r = rng.choice(rows)
        if r in whole_rows:
            continue

        if kind in ROW_KINDS:
            if r == rows[0] or any(u[0] == r for u in used):
                continue
            if kind == "row_id 중복":
                bad = people.cell(row=rows[0], column=1).value
            else:
                bad = None
            people.cell(row=r, column=1).value = bad
            whole_rows.add(r)
            mistakes.append(Mistake(SHEET_PEOPLE, r, "row_id", kind, bad))
            continue

        if not pcols:
            continue
        j = rng.choice(list(pcols))
        f = pcols[j]
        if (r, f.key) in used:
            continue
        cell = people.cell(row=r, column=j + 1)

        if kind == "필수칸 비움":
            if not f.required or f.default is not None:
                continue  # 기본값 있는 칸은 비워도 정상
            bad = None
        elif not f.allowed:
            continue  # 자유 입력 주관식은 무엇이 틀린 값인지 정할 수 없다
        elif kind in ("다른 문항 보기", "보기 번호만 적음") and f.type != "choice":
            continue
        elif kind == "다른 문항 보기":
            others = [o for g in form.fields if g.type == "choice" and g.key != f.key
                      for o in g.options if o not in f.options]
            if not others:
                continue
            bad = rng.choice(others)
        elif kind == "보기 번호만 적음":
            base = value_of(r, j)
            if base is None:
                continue
            bad = f.options.index(base) + 1  # 엑셀에 숫자로 들어간다
        else:
            base = value_of(r, j)
            if base is None:
                continue
            bad = VALUE_KINDS[kind](base)
            if bad is None or bad in f.allowed:
                continue
        cell.value = bad
        used.add((r, f.key))
        mistakes.append(Mistake(SHEET_PEOPLE, r, f.key, kind, None if bad is None else str(bad)))

    wb[MARKER_SHEET]["A3"] = f"humanizer seed={seed}: " + "; ".join(f"{m.sheet} {m.row}행 {m.key} {m.kind}" for m in mistakes)
    wb.save(out)
    return mistakes
