"""survey-autofill 명령 진입점.

  python main.py template [성인|아동]
  python main.py check   <xlsx>
  python main.py dry-run <xlsx> [--headed]
  python main.py submit  <xlsx> [--headed]
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

from src import ledger, preprocess, schema

ROOT = Path(__file__).resolve().parent
INPUT_DIR = ROOT / "입력자료"
LOG_DIR = ROOT / "log"
EVIDENCE_DIR = ROOT / "evidence"
LEDGER_PATH = LOG_DIR / "submissions.jsonl"

log = logging.getLogger("survey-autofill")


def _setup_logging(run_id: str, to_file: bool) -> None:
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S")
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    log.addHandler(sh)
    if to_file:
        LOG_DIR.mkdir(exist_ok=True)
        fh = logging.FileHandler(LOG_DIR / f"run_{run_id}.log", encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(fh)


def _print_problems(title: str, problems: list[str]) -> None:
    log.error("%s (%d건)", title, len(problems))
    for p in problems:
        log.error("  %s", p)


def cmd_template(cfg: schema.Config, which: str | None) -> int:
    from src import template

    names = [which] if which else list(cfg.forms)
    failed = False
    for name in names:
        try:
            form = schema.validate_form(cfg, name, need_ui=False)
        except schema.SchemaError as e:
            _print_problems(f"'{name}' 템플릿을 만들 수 없습니다", e.problems)
            failed = True
            continue
        out = template.build(form, INPUT_DIR / f"_template_{name}.xlsx")
        log.info("생성: %s", out.relative_to(ROOT))
    return 1 if failed else 0


def _load_batch(cfg: schema.Config, xlsx: Path, need_ui: bool) -> preprocess.Batch | None:
    if not xlsx.exists():
        log.error("파일이 없습니다: %s", xlsx)
        return None
    try:
        batch = preprocess.build(xlsx, cfg, need_ui=need_ui)
    except schema.SchemaError as e:
        _print_problems("config.yaml 문제로 시작할 수 없습니다", e.problems)
        return None
    except preprocess.ValidationFailed as e:
        _print_problems(f"검증 실패: {xlsx.name}. 아무것도 입력하지 않았습니다", e.problems)
        return None
    log.info("검증 통과: %s, 폼 %s, 응답자 %d명", xlsx.name, batch.form.name, len(batch.respondents))
    return batch


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="main.py", description="수업에서 받은 설문 응답을 왈라 폼에 대리 입력")
    ap.add_argument("--config", type=Path, default=ROOT / "config.yaml", help="설정 파일 (기본: config.yaml)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("template", help="config.yaml로 입력 양식(드롭다운 포함) 생성")
    t.add_argument("form", nargs="?", help="성인 / 아동 (생략 시 전부)")
    for name, h in (("check", "전처리·검증만 (네트워크 X)"),
                    ("dry-run", "실제 폼을 끝까지 채우되 제출하지 않음"),
                    ("submit", "실제 제출")):
        s = sub.add_parser(name, help=h)
        s.add_argument("xlsx", type=Path)
        if name != "check":
            s.add_argument("--headed", action="store_true", help="브라우저 창을 띄움")
    args = ap.parse_args(argv)

    run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    _setup_logging(run_id, to_file=args.cmd in ("dry-run", "submit"))
    cfg = schema.load(args.config)

    if args.cmd == "template":
        return cmd_template(cfg, args.form)

    browser_cmd = args.cmd in ("dry-run", "submit")
    batch = _load_batch(cfg, args.xlsx, need_ui=browser_cmd)
    if batch is None:
        return 1
    if args.cmd == "check":
        for r in batch.respondents:
            exceptions = {
                f.key: r.answers[f.key]
                for f in batch.form.by_source("참가자")
                if f.default is not None and r.answers.get(f.key) != f.default
            }
            log.info("  row_id %s: 기본값과 다른 응답 %d개%s", r.row_id, len(exceptions),
                     f" {exceptions}" if exceptions else "")
        return 0

    from src import submit  # playwright는 브라우저 명령에서만 불러온다

    try:
        submit.run(
            batch, cfg,
            dry_run=args.cmd == "dry-run",
            ledger=ledger.Ledger(LEDGER_PATH, run_id),
            evidence_root=EVIDENCE_DIR,
            headed=args.headed,
        )
    except submit.Stop as e:
        log.error("정지: %s", e)
        log.error("자동 재시도는 하지 않습니다. 원인을 확인한 뒤 다시 실행하세요. (로그: log/run_%s.log)", run_id)
        return 1
    log.info("완료. 증빙: %s", (EVIDENCE_DIR / batch.file.stem).relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
