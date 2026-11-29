"""config.yaml의 화이트리스트로 드롭다운이 걸린 빈 입력 양식을 만든다."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter, quote_sheetname
from openpyxl.worksheet.datavalidation import DataValidation

from . import schema
from .preprocess import FORM_KEY, ROW_ID, SHEET_INFO, SHEET_PEOPLE

OPTIONS_SHEET = "_보기"
PEOPLE_ROWS = 200  # 드롭다운을 걸어 둘 참가자 행 수
HEAD = Font(bold=True)
DEFAULT_FILL = PatternFill("solid", fgColor="FFF2CC")


def build(form: schema.Form, out: Path) -> Path:
    wb = Workbook()
    info = wb.active
    info.title = SHEET_INFO
    people = wb.create_sheet(SHEET_PEOPLE)
    opts = wb.create_sheet(OPTIONS_SHEET)
    opts.sheet_state = "hidden"

    # 보기 목록을 숨김 시트에 한 열씩 적고, 드롭다운은 그 범위를 참조한다(255자 제한 회피).
    ranges: dict[str, str] = {}
    col = 0
    for f in form.fields:
        if f.type != "choice":
            continue
        col += 1
        letter = get_column_letter(col)
        opts.cell(row=1, column=col, value=f.key)
        for i, o in enumerate(f.options, start=2):
            opts.cell(row=i, column=col, value=o)
        ranges[f.key] = f"{quote_sheetname(OPTIONS_SHEET)}!${letter}$2:${letter}${len(f.options) + 1}"

    def dropdown(ws, key: str, cell_range: str) -> None:
        dv = DataValidation(type="list", formula1=ranges[key], allow_blank=True)
        dv.error = "보기 중에서만 고를 수 있습니다."
        dv.errorTitle = "허용되지 않은 값"
        dv.showErrorMessage = True
        ws.add_data_validation(dv)
        dv.add(cell_range)

    # 수업정보
    info.append(["항목", "값", "설명"])
    info.append([FORM_KEY, form.name, "바꾸지 마세요"])
    for f in form.by_source("수업정보"):
        info.append([f.key, None, f.question])
        if f.type == "choice":
            dropdown(info, f.key, f"B{info.max_row}")
    for c in info[1]:
        c.font = HEAD
    info.column_dimensions["A"].width = 18
    info.column_dimensions["B"].width = 40
    info.column_dimensions["C"].width = 60

    # 참가자
    pf = form.by_source("참가자")
    people.append([ROW_ID] + [f.key for f in pf])
    people["A1"].comment = Comment("응답자 번호. 비우거나 중복되면 안 됩니다. 응답지 번호와 맞춰 두면 확인이 쉽습니다.", "survey-autofill")
    for j, f in enumerate(pf, start=2):
        letter = get_column_letter(j)
        head = people[f"{letter}1"]
        if f.default:
            blank = f"빈칸 = 기본값 '{f.default}'. 손 든 사람만 실제 답을 적으세요."
            head.fill = DEFAULT_FILL
        else:
            blank = "빈칸 = 미응답" + (" (필수 문항이라 검증 실패)" if f.required else "")
        head.comment = Comment(f"{f.question}\n\n{blank}", "survey-autofill")
        people.column_dimensions[letter].width = 16
        if f.type == "choice":
            dropdown(people, f.key, f"{letter}2:{letter}{PEOPLE_ROWS + 1}")
    for c in people[1]:
        c.font = HEAD
    people.freeze_panes = "B2"

    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out
