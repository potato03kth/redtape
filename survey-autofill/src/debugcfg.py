"""debug.yaml(디버깅용 합성 데이터 설정) 로드와 검증. 실제 제출과 무관하다."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .preprocess import SHEET_INFO, SHEET_PEOPLE
from .synthetic import ALL_KINDS, SOLO_KINDS

ALLOWED_TOP = {"randomizer", "humanizer", "test"}


class DebugConfigError(Exception):
    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("\n".join(problems))


@dataclass
class DebugSettings:
    n: int = 20
    seed: int = 1
    count: int = 5
    row_density: float | None = None
    sheets: tuple[str, ...] = (SHEET_PEOPLE, SHEET_INFO)
    fields: list[str] = field(default_factory=list)
    weights: dict[str, float] = field(default_factory=dict)
    test_seeds: int = 12
    test_n: int = 12
    test_count: int = 8

    def mistake_count(self, rows: int) -> int:
        if self.row_density is None:
            return self.count
        return max(1, round(rows * self.row_density))

    def active_kinds(self) -> tuple[str, ...]:
        return tuple(k for k in ALL_KINDS if self.weights.get(k, 0 if k in SOLO_KINDS else 1) > 0)


def _int(problems, where, v, lo=1):
    if not isinstance(v, int) or isinstance(v, bool) or v < lo:
        problems.append(f"{where}: {lo} 이상의 정수여야 합니다 (현재 {v!r}).")
        return None
    return v


def load(path: Path) -> DebugSettings:
    """debug.yaml을 읽는다. 파일이 없으면 기본값."""
    if not path.exists():
        return DebugSettings()
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    problems: list[str] = []
    for k in set(raw) - ALLOWED_TOP:
        problems.append(f"모르는 항목 '{k}'. 가능한 값: {', '.join(sorted(ALLOWED_TOP))}")
    r, h, t = raw.get("randomizer") or {}, raw.get("humanizer") or {}, raw.get("test") or {}
    for name, sec, allowed in (("randomizer", r, {"n", "seed"}),
                               ("humanizer", h, {"count", "row_density", "sheets", "fields", "weights"}),
                               ("test", t, {"seeds", "n", "count"})):
        for k in set(sec) - allowed:
            problems.append(f"{name}.{k}: 모르는 항목입니다. 가능한 값: {', '.join(sorted(allowed))}")

    s = DebugSettings()
    s.n = _int(problems, "randomizer.n", r.get("n", s.n)) or s.n
    s.seed = _int(problems, "randomizer.seed", r.get("seed", s.seed), lo=0) or s.seed
    s.count = _int(problems, "humanizer.count", h.get("count", s.count)) or s.count
    dens = h.get("row_density")
    if dens is not None and (not isinstance(dens, (int, float)) or not 0 < dens <= 1):
        problems.append(f"humanizer.row_density: 0보다 크고 1 이하여야 합니다 (현재 {dens!r}).")
    else:
        s.row_density = dens
    sheets = h.get("sheets", list(s.sheets))
    bad = [x for x in sheets or [] if x not in (SHEET_PEOPLE, SHEET_INFO)]
    if not sheets or bad:
        problems.append(f"humanizer.sheets: {SHEET_PEOPLE}, {SHEET_INFO} 중에서 하나 이상 (현재 {sheets!r}).")
    else:
        s.sheets = tuple(sheets)
    s.fields = [str(x) for x in (h.get("fields") or [])]
    weights = h.get("weights") or {}
    for k, w in weights.items():
        if k not in ALL_KINDS:
            problems.append(f"humanizer.weights: 모르는 유형 '{k}'. 가능한 값: {', '.join(ALL_KINDS)}")
        elif not isinstance(w, (int, float)) or isinstance(w, bool) or w < 0:
            problems.append(f"humanizer.weights.{k}: 0 이상의 숫자여야 합니다 (현재 {w!r}).")
    s.weights = {k: float(w) for k, w in weights.items() if k in ALL_KINDS and isinstance(w, (int, float))}
    if not problems:
        active = s.active_kinds()
        if not active:
            problems.append("humanizer.weights: 가중치가 0보다 큰 유형이 하나도 없습니다.")
        elif any(k in SOLO_KINDS for k in active) and len(active) > 1:
            problems.append("humanizer.weights: '머리글 오타'는 다른 유형과 섞을 수 없습니다. 0으로 두고 --kinds로 단독 실행하세요.")
    s.test_seeds = _int(problems, "test.seeds", t.get("seeds", s.test_seeds)) or s.test_seeds
    s.test_n = _int(problems, "test.n", t.get("n", s.test_n), lo=2) or s.test_n
    s.test_count = _int(problems, "test.count", t.get("count", s.test_count)) or s.test_count
    if problems:
        raise DebugConfigError(problems)
    return s


def check_fields(s: DebugSettings, form) -> list[str]:
    keys = {f.key for f in form.fields}
    return [f"humanizer.fields: 폼 '{form.name}'에 없는 문항 '{k}'" for k in s.fields if k not in keys]
