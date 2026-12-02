"""survey-autofill 명령 진입점.

일반 사용 (엑셀 하나만 다룬다):
  python main.py run    <xlsx>     # check → dry-run → 증빙 확인 → submit 을 한 번에
  python main.py status <xlsx>     # 이 파일이 어디까지 진행됐는지

단계별 (고급):
  python main.py template [성인|아동]
  python main.py check   <xlsx>
  python main.py dry-run <xlsx> [--headed]
  python main.py submit  <xlsx> [--headed]

디버깅 전용 (실제 제출 불가):
  python main.py debug-data <성인|아동> [--humanize [K]] [--n N] [--seed S] [--kinds 유형,유형]   # 설정: debug.yaml
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from src import ledger, preprocess, process, schema

ROOT = Path(__file__).resolve().parent
# 입력자료·log·evidence가 놓이는 곳. 테스트는 환경변수로 임시 폴더를 지정한다.
WORK = Path(os.environ.get("SURVEY_AUTOFILL_WORKDIR") or ROOT).resolve()
INPUT_DIR = WORK / "입력자료"
LOG_DIR = WORK / "log"
EVIDENCE_DIR = WORK / "evidence"
LEDGER_PATH = LOG_DIR / "submissions.jsonl"
PROCESS_PATH = LOG_DIR / "process.jsonl"
CONFIRM_WORD = "제출"

log = logging.getLogger("survey-autofill")


def _setup_logging(run_id: str, to_file: bool) -> None:
    log.handlers.clear()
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


def _rel(p: Path) -> Path:
    try:
        return p.resolve().relative_to(WORK)
    except ValueError:
        return p


def _print_problems(title: str, problems: list[str]) -> None:
    log.error("%s (%d건)", title, len(problems))
    for p in problems:
        log.error("  %s", p)


class App:
    def __init__(self, cfg: schema.Config, run_id: str, headed: bool = False):
        self.cfg = cfg
        self.run_id = run_id
        self.headed = headed
        self.proc = process.Process(PROCESS_PATH, run_id)
        self.ledger = ledger.Ledger(LEDGER_PATH, run_id)

    # ---------------------------------------------------------------- 단계
    def check(self, xlsx: Path, *, need_ui: bool) -> preprocess.Batch | None:
        if not xlsx.exists():
            log.error("파일이 없습니다: %s", xlsx)
            return None
        try:
            batch = preprocess.build(xlsx, self.cfg, need_ui=need_ui)
        except schema.SchemaError as e:
            _print_problems("config.yaml 문제로 시작할 수 없습니다", e.problems)
            self.proc.record(xlsx.name, "check", "fail", "config.yaml 미완성 또는 오류")
            return None
        except preprocess.ValidationFailed as e:
            _print_problems(f"검증 실패: {xlsx.name}. 아무것도 입력하지 않았습니다", e.problems)
            self.proc.record(xlsx.name, "check", "fail", f"{len(e.problems)}건")
            return None
        log.info("검증 통과: %s, 폼 %s, 응답자 %d명%s", xlsx.name, batch.form.name, len(batch.respondents),
                 " (디버깅용 합성 데이터)" if batch.synthetic else "")
        self.proc.record(xlsx.name, "check", "ok", f"응답자 {len(batch.respondents)}명")
        return batch

    def browser(self, batch: preprocess.Batch, *, dry_run: bool) -> bool:
        from src import submit  # playwright는 브라우저 단계에서만 불러온다

        stage = "dry-run" if dry_run else "submit"
        try:
            submit.run(batch, self.cfg, dry_run=dry_run, ledger=self.ledger,
                       evidence_root=EVIDENCE_DIR, headed=self.headed)
        except submit.Stop as e:
            log.error("정지: %s", e)
            log.error("자동 재시도는 하지 않습니다. 원인을 확인한 뒤 다시 실행하세요. (로그: log/run_%s.log)", self.run_id)
            self.proc.record(batch.file.name, stage, "fail", str(e))
            return False
        self.proc.record(batch.file.name, stage, "ok")
        log.info("%s 완료. 증빙: %s", stage, _rel(self.evidence_dir(batch, stage)))
        return True

    def confirm(self, batch: preprocess.Batch) -> bool:
        shots = _rel(self.evidence_dir(batch, "dry-run"))
        print(f"\n제출 직전 화면 스크린샷: {shots}/")
        print(f"응답자 {len(batch.respondents)}명. 스크린샷을 확인했고 제출하려면 '{CONFIRM_WORD}'를 입력하세요. 그 밖의 입력은 중단합니다.")
        try:
            answer = input("> ").strip()
        except EOFError:
            answer = ""
        ok = answer == CONFIRM_WORD
        self.proc.record(batch.file.name, "confirm", "ok" if ok else "declined")
        if not ok:
            log.info("제출하지 않고 끝냅니다. 나중에 'python main.py submit %s'로 이어서 할 수 있습니다.", batch.file.name)
        return ok

    @staticmethod
    def evidence_dir(batch: preprocess.Batch, stage: str) -> Path:
        from src.submit import evidence_dir
        return evidence_dir(EVIDENCE_DIR, batch.file, dry_run=stage == "dry-run")

    # ---------------------------------------------------------------- 명령
    def cmd_run(self, xlsx: Path) -> int:
        batch = self.check(xlsx, need_ui=True)
        if batch is None or not self.browser(batch, dry_run=True):
            return 1
        from src import submit
        reason = submit.refuse_reason(batch, self.cfg)
        if reason:
            log.error("dry-run까지만 하고 멈춥니다: %s", reason)
            return 1
        if not self.confirm(batch):
            return 0
        return 0 if self.browser(batch, dry_run=False) else 1

    def cmd_status(self, xlsx: Path) -> int:
        name = xlsx.name
        hist = self.proc.history(name)
        state = self.ledger.last_state(name)
        print(f"[{name}]")
        if not hist and not state:
            print("  기록 없음. 'python main.py run %s'로 시작하세요." % xlsx)
            return 0
        print("  단계별 마지막 기록:")
        for stage in process.STAGES:
            last = next((r for r in reversed(hist) if r["stage"] == stage), None)
            if last:
                detail = f" - {last['detail'].splitlines()[0]}" if last.get("detail") else ""
                print(f"    {stage:8} {last['status']:8} {last['at']}{detail}")
            else:
                print(f"    {stage:8} -")
        counts: dict[str, int] = {}
        for rec in state.values():
            counts[rec["result"]] = counts.get(rec["result"], 0) + 1
        print("  제출 원장(행별 마지막 상태): " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "없음"))
        unknown = sorted(rid for rid, rec in state.items() if rec["result"] in ledger.UNKNOWN)
        if unknown:
            print(f"  ! 제출 여부 불명: {', '.join(unknown)}  → CLAUDE.md '결과 불명 처리' 참고")
        if xlsx.exists():
            try:
                batch = preprocess.build(xlsx, self.cfg)
            except (schema.SchemaError, preprocess.ValidationFailed):
                print("  (엑셀이 현재 검증을 통과하지 못해 남은 행 수를 셀 수 없습니다. check로 확인하세요.)")
            else:
                left = [r.row_id for r in batch.respondents if state.get(r.row_id, {}).get("result") not in ledger.DONE]
                print(f"  남은 행: {len(left)} / {len(batch.respondents)}")
        return 0


def cmd_template(cfg: schema.Config, which: str | None) -> int:
    from src import template

    failed = False
    for name in ([which] if which else list(cfg.forms)):
        try:
            form = schema.validate_form(cfg, name, need_ui=False)
        except schema.SchemaError as e:
            _print_problems(f"'{name}' 템플릿을 만들 수 없습니다", e.problems)
            failed = True
            continue
        out = template.build(form, INPUT_DIR / f"_template_{name}.xlsx")
        log.info("생성: %s", _rel(out))
    return 1 if failed else 0


def cmd_debug_data(cfg: schema.Config, args: argparse.Namespace) -> int:
    """debug.yaml 설정으로 합성 데이터를 만든다. 명령줄 옵션이 있으면 그 값이 우선."""
    from src import debugcfg, synthetic

    try:
        form = schema.validate_form(cfg, args.form, need_ui=False)
        st = debugcfg.load(args.debug_config)
    except schema.SchemaError as e:
        _print_problems("합성 데이터를 만들 수 없습니다", e.problems)
        return 1
    except debugcfg.DebugConfigError as e:
        _print_problems(f"{args.debug_config.name} 설정 오류", e.problems)
        return 1
    if problems := debugcfg.check_fields(st, form):
        _print_problems(f"{args.debug_config.name} 설정 오류", problems)
        return 1

    n = args.n or st.n
    seed = st.seed if args.seed is None else args.seed
    out = synthetic.randomize(form, INPUT_DIR / f"_합성_{form.name}_s{seed}.xlsx", n=n, seed=seed)
    log.info("합성 데이터(디버깅 전용, 제출 불가): %s, 응답자 %d명", _rel(out), n)
    if args.humanize is None:
        return 0

    count = args.humanize if args.humanize > 0 else st.mistake_count(n)
    kinds = [k.strip() for k in args.kinds.split(",")] if args.kinds else None
    bad = INPUT_DIR / f"_합성_{form.name}_s{seed}_실수{count}.xlsx"
    try:
        mistakes = synthetic.humanize(
            out, bad, form, seed=seed, count=count,
            kinds=kinds or st.active_kinds(),
            weights=None if kinds else st.weights,  # --kinds를 주면 그 유형만 균등하게
            fields=st.fields or None, sheets=st.sheets,
        )
    except ValueError as e:
        log.error("%s", e)
        return 1
    log.info("입력 실수 %d개를 넣은 파일: %s", len(mistakes), _rel(bad))
    if len(mistakes) < count:
        log.warning("요청한 %d개 중 %d개만 넣었습니다 (대상 문항·시트가 좁거나 응답자가 적음).", count, len(mistakes))
    for m in mistakes:
        log.info("  [%s %d행] %s: %s (%r)", m.sheet, m.row, m.key, m.kind, m.value)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="main.py", description="수업에서 받은 설문 응답을 왈라 폼에 대리 입력")
    ap.add_argument("--config", type=Path, default=ROOT / "config.yaml", help="설정 파일 (기본: config.yaml)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, h in (("run", "check → dry-run → 확인 → submit 한 번에"),
                    ("status", "진행 상황 보기"),
                    ("check", "전처리·검증만 (네트워크 X)"),
                    ("dry-run", "실제 폼을 끝까지 채우되 제출하지 않음"),
                    ("submit", "실제 제출")):
        s = sub.add_parser(name, help=h)
        s.add_argument("xlsx", type=Path)
        if name in ("run", "dry-run", "submit"):
            s.add_argument("--headed", action="store_true", help="브라우저 창을 띄움")
    t = sub.add_parser("template", help="config.yaml로 입력 양식(드롭다운 포함) 생성")
    t.add_argument("form", nargs="?", help="성인 / 아동 (생략 시 전부)")
    d = sub.add_parser("debug-data", help="디버깅용 합성 엑셀 생성 (실제 제출 불가)")
    d.add_argument("form", help="성인 / 아동")
    d.add_argument("--n", type=int, help="합성 응답자 수 (기본: debug.yaml)")
    d.add_argument("--seed", type=int, help="기본: debug.yaml")
    d.add_argument("--humanize", type=int, nargs="?", const=0, metavar="K",
                   help="입력 실수를 넣은 파일도 생성. K를 생략하면 debug.yaml의 count/row_density")
    d.add_argument("--kinds", help="humanizer 실수 유형(쉼표로 구분). 주면 debug.yaml 가중치 대신 이 유형만 균등하게")
    d.add_argument("--debug-config", type=Path, default=ROOT / "debug.yaml", help="디버깅 설정 파일 (기본: debug.yaml)")
    args = ap.parse_args(argv)

    run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    _setup_logging(run_id, to_file=args.cmd in ("run", "dry-run", "submit"))
    cfg = schema.load(args.config)

    if args.cmd == "template":
        return cmd_template(cfg, args.form)
    if args.cmd == "debug-data":
        return cmd_debug_data(cfg, args)

    app = App(cfg, run_id, headed=getattr(args, "headed", False))
    if args.cmd == "run":
        return app.cmd_run(args.xlsx)
    if args.cmd == "status":
        return app.cmd_status(args.xlsx)

    batch = app.check(args.xlsx, need_ui=args.cmd != "check")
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
    if args.cmd == "submit" and not app.proc.last_ok(batch.file.name, "dry-run"):
        log.error("이 파일은 성공한 dry-run 기록이 없어 제출하지 않습니다. 'python main.py run %s'를 쓰세요.", args.xlsx)
        return 1
    return 0 if app.browser(batch, dry_run=args.cmd == "dry-run") else 1


if __name__ == "__main__":
    sys.exit(main())
