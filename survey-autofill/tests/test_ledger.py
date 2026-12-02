import json

from src import ledger as L
from src import preprocess, process
from src.submit import refuse_reason

from conftest import INFO, ROWS, write_xlsx


def test_last_state_is_last_event_per_row(tmp_path):
    lg = L.Ledger(tmp_path / "s.jsonl", "r1")
    lg.append("a.xlsx", "1", L.SUBMITTING)
    lg.append("a.xlsx", "1", L.SUCCESS, response_id="X")
    lg.append("a.xlsx", "2", L.SUBMITTING)
    lg.append("b.xlsx", "1", L.FAILED_BEFORE_CLICK)
    st = lg.last_state("a.xlsx")
    assert st["1"]["result"] == L.SUCCESS and st["2"]["result"] == L.SUBMITTING
    assert lg.last_state("b.xlsx")["1"]["result"] == L.FAILED_BEFORE_CLICK
    assert len((tmp_path / "s.jsonl").read_text(encoding="utf-8").splitlines()) == 4


def test_manual_line_resolves_unknown(tmp_path):
    p = tmp_path / "s.jsonl"
    lg = L.Ledger(p, "r1")
    lg.append("a.xlsx", "1", L.FAILED_AFTER_CLICK)
    with p.open("a", encoding="utf-8") as fp:
        fp.write(L.manual_line("a.xlsx", "1", L.MANUAL_SUBMITTED) + "\n")
    assert lg.last_state("a.xlsx")["1"]["result"] in L.DONE
    assert json.loads(p.read_text(encoding="utf-8").splitlines()[-1])["run"] == "manual"


def test_process_last_ok(tmp_path):
    pr = process.Process(tmp_path / "p.jsonl", "r1")
    assert pr.last_ok("a.xlsx", "dry-run") is None
    pr.record("a.xlsx", "dry-run", "ok")
    assert pr.last_ok("a.xlsx", "dry-run")
    pr.record("a.xlsx", "dry-run", "fail", "drift")
    assert pr.last_ok("a.xlsx", "dry-run") is None


def test_synthetic_never_submits_to_real_host(work, cfg, form):
    from src import synthetic

    x = synthetic.randomize(form, work / "r.xlsx", n=3, seed=1)
    b = preprocess.build(x, cfg)  # cfg의 base_url은 로컬이 아님
    assert "합성 데이터" in refuse_reason(b, cfg)
    real = preprocess.build(write_xlsx(form, work / "a.xlsx", INFO, ROWS), cfg)
    assert refuse_reason(real, cfg) is None
