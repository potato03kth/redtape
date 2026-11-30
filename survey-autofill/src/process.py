"""프로세스 추적 log/process.jsonl. 파일별로 어느 단계까지 했는지 남긴다. append-only.

한 줄 = 한 단계 이벤트: {"file", "run", "stage", "status", "at", "detail"}
stage: check | dry-run | confirm | submit
status: ok | fail | declined
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

STAGES = ("check", "dry-run", "confirm", "submit")


class Process:
    def __init__(self, path: Path, run_id: str):
        self.path = path
        self.run_id = run_id

    def record(self, file_name: str, stage: str, status: str, detail: str = "") -> None:
        rec = {
            "file": file_name,
            "run": self.run_id,
            "stage": stage,
            "status": status,
            "at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "detail": detail[:2000],
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fp.flush()
            os.fsync(fp.fileno())

    def history(self, file_name: str) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                if rec.get("file") == file_name:
                    out.append(rec)
        return out

    def last_ok(self, file_name: str, stage: str) -> dict | None:
        for rec in reversed(self.history(file_name)):
            if rec["stage"] == stage:
                return rec if rec["status"] == "ok" else None
        return None
