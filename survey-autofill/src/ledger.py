"""제출 원장 log/submissions.jsonl. append-only: 기존 줄을 고치거나 지우지 않는다."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

SUBMITTING = "submitting"
SUCCESS = "success"
FAILED_BEFORE_CLICK = "failed_before_click"
FAILED_AFTER_CLICK = "failed_after_click"
MANUAL_SUBMITTED = "manual_submitted"
MANUAL_NOT_SUBMITTED = "manual_not_submitted"

DONE = {SUCCESS, MANUAL_SUBMITTED}          # 다시 넣으면 중복
UNKNOWN = {SUBMITTING, FAILED_AFTER_CLICK}  # 들어갔는지 모름 → 사람 확인 전까지 진행 금지


class Ledger:
    def __init__(self, path: Path, run_id: str):
        self.path = path
        self.run_id = run_id

    def _read(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for n, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), start=1):
            if line.strip():
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError as e:
                    raise RuntimeError(f"원장 {self.path} {n}번째 줄을 읽을 수 없습니다: {e}") from e
        return out

    def last_state(self, file_name: str) -> dict[str, dict]:
        """이 파일의 row_id별 마지막 이벤트."""
        state: dict[str, dict] = {}
        for rec in self._read():
            if rec.get("file") == file_name:
                state[str(rec.get("row_id"))] = rec
        return state

    def append(self, file_name: str, row_id: str, result: str, **extra) -> None:
        rec = {
            "file": file_name,
            "row_id": row_id,
            "result": result,
            "at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "run": self.run_id,
            **extra,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fp.flush()
            os.fsync(fp.fileno())  # 전원이 나가도 기록이 남도록


def manual_line(file_name: str, row_id: str, result: str) -> str:
    rec = {
        "file": file_name,
        "row_id": row_id,
        "result": result,
        "at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "run": "manual",
        "note": "재단 쪽 접수 여부를 사람이 확인함",
    }
    return json.dumps(rec, ensure_ascii=False)
