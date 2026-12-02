from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mockform import FORM_ID, MockForm  # noqa: E402
from src import schema  # noqa: E402

# 로컬 가짜 폼과 짝을 이루는 테스트 스키마. 실제 폼 스키마가 아니다.
TEST_FIELDS = [
    {"key": "장소", "uuid": "u-place", "question": "교육 장소는 어디입니까?", "type": "text", "source": "수업정보", "required": True,
     "known_values": ["테스트 도서관", "지실마을 키움 작은도서관", "고실마을 작은도서관", "새솔마을 어린이 도서관"]},
    {"key": "지역", "uuid": "u-region", "question": "지역을 골라 주세요", "type": "choice",
     "options": ["① 서울", "⑤ 광주", "⑥ 대구"], "source": "수업정보", "required": True},
    {"key": "시설유형", "uuid": "u-kind", "question": "시설 유형을 골라 주세요", "type": "choice",
     "options": ["① 아파트", "② 도서관"], "custom_input": True, "source": "수업정보", "required": True},
    # 질문의 {프로그램명}은 local 값으로 채워진다
    {"key": "수업", "uuid": "u-prog", "question": "{프로그램명}에서 참여한 수업을 골라 주세요", "type": "checkbox",
     "options": ["(가)풍선", "(나)전기", "(다)슬라임"], "source": "수업정보", "required": True},
    {"key": "성별", "uuid": "u-sex", "question": "성별은?", "type": "choice", "options": ["남자", "여자"],
     "source": "참가자", "required": True},
    {"key": "만족1", "uuid": "u-s1", "question": "수업이 재미있었다", "type": "choice",
     "options": ["매우 그렇다", "그렇다", "보통이다", "그렇지 않다"], "source": "참가자", "required": True, "default": "매우 그렇다"},
    {"key": "만족2", "uuid": "u-s2", "question": "다시 참여하고 싶다", "type": "choice",
     "options": ["매우 그렇다", "그렇다", "보통이다", "그렇지 않다"], "source": "참가자", "required": True, "default": "매우 그렇다"},
    {"key": "의견", "uuid": "u-memo", "question": "하고 싶은 말", "type": "text", "source": "참가자", "required": False},
]
# 가짜 폼 input name ↔ 문항 key
NAME_TO_KEY = {"place": "장소", "region": "지역", "kind": "시설유형", "prog": "수업", "sex": "성별", "s1": "만족1", "s2": "만족2", "memo": "의견"}


def make_config(path: Path, base_url: str) -> Path:
    cfg = {
        "run": {
            "base_url": base_url, "headless": True, "timeout_ms": 5000, "submit_timeout_ms": 5000,
            "slow_mo_ms": 0, "viewport": {"width": 1000, "height": 800},
            "chromium_executable": os.environ.get("PW_CHROMIUM_EXECUTABLE") or None,
        },
        "ui": {"next_button": "다음 →", "submit_button": "제출하기"},
        "forms": {"성인": {"form_id": FORM_ID, "pages": [["장소", "지역", "시설유형", "수업", "성별"], ["만족1", "만족2", "의견"]],
                           "fields": TEST_FIELDS}},
    }
    path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    # config 옆의 local.yaml: 문항의 {프로그램명}을 채우는 로컬 값
    (path.parent / "local.yaml").write_text('프로그램명: "테스트 프로그램"\n', encoding="utf-8")
    return path


@pytest.fixture
def mock():
    m = MockForm()
    yield m
    m.close()


@pytest.fixture
def work(tmp_path):
    (tmp_path / "입력자료").mkdir()
    return tmp_path


@pytest.fixture
def cfg_path(work, mock):
    return make_config(work / "config.yaml", mock.url)


@pytest.fixture
def offline_cfg_path(work):
    return make_config(work / "config_offline.yaml", "https://form.example.invalid")


@pytest.fixture
def cfg(offline_cfg_path):
    return schema.load(offline_cfg_path)


@pytest.fixture
def form(cfg):
    return schema.validate_form(cfg, "성인", need_ui=True)


@pytest.fixture
def cli(work):
    """main.py를 실제 명령처럼 실행한다. 반환: CompletedProcess(stdout에 로그 포함)."""

    def run(cfg_path: Path, *args: str, input: str | None = None) -> subprocess.CompletedProcess:
        env = {**os.environ, "SURVEY_AUTOFILL_WORKDIR": str(work), "PYTHONIOENCODING": "utf-8"}
        return subprocess.run(
            [sys.executable, str(ROOT / "main.py"), "--config", str(cfg_path), *map(str, args)],
            input=input, capture_output=True, text=True, env=env, timeout=180,
        )

    return run


def write_xlsx(form, path: Path, info: dict, rows: list[list]) -> Path:
    """템플릿으로 엑셀을 만들고 수업정보·참가자 값을 채운다."""
    from openpyxl import load_workbook

    from src import template

    template.build(form, path)
    wb = load_workbook(path)
    for row in wb["수업정보"].iter_rows(min_row=3):
        row[1].value = info.get(row[0].value)
    for r in rows:
        wb["참가자"].append(r)
    wb.save(path)
    return path


INFO = {"장소": "테스트 도서관", "지역": "⑤ 광주", "시설유형": "② 도서관", "수업": "(나)전기"}
# row_id, 성별, 만족1, 만족2, 의견  (빈칸 = 기본값 / 미응답)
ROWS = [
    ["1", "여자", None, None, None],
    ["2", "남자", "그렇다", None, "재밌어요"],
    ["3", "여자", None, "보통이다", None],
]
