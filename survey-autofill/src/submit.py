"""사이트에 접근하는 유일한 모듈.

실제 폼 화면을 사람처럼 채우고 버튼을 누른다. API를 직접 부르지 않는다.
어떤 실패든 그 자리에서 Stop을 던져 전체를 멈춘다. 재시도하지 않는다.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from playwright.sync_api import Locator, Page, sync_playwright

from . import ledger as L
from .preprocess import Batch, Respondent
from .schema import Config, Field, Form

log = logging.getLogger("survey-autofill")


LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}  # 합성 데이터를 제출해도 되는 곳(로컬 가짜 폼)


class Stop(Exception):
    """전체 정지. 메시지는 사람이 읽을 원인."""


def _safe(name: str) -> str:
    return re.sub(r"[^\w.-]", "_", name)


def evidence_dir(root: Path, xlsx: Path, *, dry_run: bool) -> Path:
    return root / _safe(xlsx.stem) / ("dry-run" if dry_run else "submit")


def refuse_reason(batch: Batch, cfg: Config) -> str | None:
    """이 묶음을 제출하면 안 되는 이유. 합성 데이터는 로컬 가짜 폼에만 제출할 수 있다."""
    host = urlparse(cfg.run["base_url"]).hostname or ""
    if batch.synthetic and host not in LOCAL_HOSTS:
        return f"{batch.file.name}은(는) 디버깅용 합성 데이터입니다. 실제 폼({host})에는 제출하지 않습니다."
    return None


# ---------------------------------------------------------------- 화면 탐색
# 왈라 폼의 실제 DOM을 아직 보지 못했다. 그래서 "질문 문구가 정확히 일치하는 요소 → 입력 요소를 품은
# 가장 가까운 조상"을 문항 컨테이너로 본다. 첫 dry-run에서 맞지 않으면 이 함수만 고친다.

def _question_container(page: Page, f: Field) -> Locator:
    q = page.get_by_text(f.question, exact=True)
    n = q.count()
    if n != 1:
        raise Stop(f"문항 '{f.key}'의 질문 문구가 화면에 {n}번 보입니다 (1번이어야 함): {f.question!r}")
    c = q.locator(
        "xpath=ancestor::*[.//input or .//textarea or .//*[@role='radio'] or .//*[@role='checkbox']][1]"
    )
    if c.count() != 1:
        raise Stop(f"문항 '{f.key}'의 입력 영역을 찾지 못했습니다.")
    return c


def _text_input(c: Locator, f: Field) -> Locator:
    box = c.locator("textarea, input[type='text'], input:not([type])")
    if box.count() != 1:
        raise Stop(f"문항 '{f.key}'(주관식)의 입력칸이 {box.count()}개입니다 (1개여야 함).")
    return box


def _choice_inputs(c: Locator) -> Locator:
    return c.locator("input[type='radio'], input[type='checkbox'], [role='radio'], [role='checkbox']")


def _button(page: Page, text: str) -> Locator:
    b = page.get_by_role("button", name=text, exact=True)
    if b.count() != 1:
        # 버튼 문구가 config와 다를 때 바로 고칠 수 있게, 지금 화면에 보이는 버튼을 알려 준다
        seen = [t.strip() for t in page.get_by_role("button").all_inner_texts() if t.strip()]
        raise Stop(f"'{text}' 버튼이 화면에 {b.count()}개입니다 (1개여야 함). 화면에 보이는 버튼: {seen}")
    return b


# ---------------------------------------------------------------- drift 검사

def _drift_check(page: Page, fields: list[Field]) -> None:
    problems: list[str] = []
    for f in fields:
        try:
            c = _question_container(page, f)
        except Stop as e:
            problems.append(str(e))
            continue
        if f.type == "text":
            try:
                _text_input(c, f)
            except Stop as e:
                problems.append(str(e))
            continue
        for o in f.options:
            n = c.get_by_text(o, exact=True).count()
            if n != 1:
                problems.append(f"문항 '{f.key}': 보기 {o!r}이(가) 화면에 {n}번 보입니다 (1번이어야 함).")
        n_inputs = _choice_inputs(c).count()
        # custom_input 문항은 화면에 '직접 입력' 보기가 더 있어서 개수를 비교하지 않는다
        if n_inputs and n_inputs != len(f.options) and not f.custom_input:
            problems.append(f"문항 '{f.key}': 화면 보기 수 {n_inputs}개, config 보기 수 {len(f.options)}개.")
    if problems:
        raise Stop("화면이 config.yaml과 다릅니다(drift). 재단이 폼을 바꿨을 수 있습니다:\n  - " + "\n  - ".join(problems))


# ---------------------------------------------------------------- 입력

def _fill(page: Page, f: Field, value: str | None) -> None:
    if value is None:
        return  # 선택 문항 미응답: 건드리지 않는다
    c = _question_container(page, f)
    if f.type == "text":
        box = _text_input(c, f)
        box.fill(value)
        if box.input_value() != value:
            raise Stop(f"문항 '{f.key}': 입력한 값이 화면에 그대로 들어가지 않았습니다.")
        return
    opt = c.get_by_text(value, exact=True)
    if opt.count() != 1:
        raise Stop(f"문항 '{f.key}': 보기 {value!r}와 정확히 일치하는 항목이 화면에 {opt.count()}개입니다.")
    opt.click()
    inputs = _choice_inputs(c)
    if inputs.count():
        checked = c.locator("input:checked, [aria-checked='true']").count()
        if checked != 1:
            raise Stop(f"문항 '{f.key}': 클릭 후 선택된 보기가 {checked}개입니다 (1개여야 함).")


def _fill_all_pages(page: Page, form: Form, r: Respondent, cfg: Config, shots: Path, drift: bool) -> None:
    for i, keys in enumerate(form.pages, start=1):
        fields = [form.field(k) for k in keys]
        page.get_by_text(fields[0].question, exact=True).wait_for(state="visible")
        if drift:
            _drift_check(page, fields)
            log.info("  drift 검사 통과: %d페이지", i)
        for f in fields:
            _fill(page, f, r.answers.get(f.key))
        page.screenshot(path=str(shots / f"{_safe(r.row_id)}_p{i}.png"), full_page=True)
        if i < len(form.pages):
            _button(page, cfg.ui["next_button"]).click()


# ---------------------------------------------------------------- 제출 판정

def _find_response_id(body: Any) -> str | None:
    if isinstance(body, dict):
        for k, v in body.items():
            if k.lower() == "responseid" and isinstance(v, (str, int)) and str(v):
                return str(v)
            found = _find_response_id(v)
            if found:
                return found
    elif isinstance(body, list):
        for v in body:
            found = _find_response_id(v)
            if found:
                return found
    return None


def _json_response_id(resp) -> str | None:
    """응답 본문에서 responseId를 찾는다. 페이지가 이미 넘어가 본문이 사라졌으면 None."""
    try:
        body = resp.json()
    except Exception:
        try:
            text = resp.text().strip()
        except Exception:
            return None
        return text.strip('"') if re.fullmatch(r'"?[\w-]{6,}"?', text) else None
    if isinstance(body, str) and body:
        return body
    return _find_response_id(body)


# ---------------------------------------------------------------- 실행

def run(batch: Batch, cfg: Config, *, dry_run: bool, ledger: L.Ledger, evidence_root: Path, headed: bool) -> None:
    form = batch.form
    file_name = batch.file.name
    if not dry_run and (reason := refuse_reason(batch, cfg)):
        raise Stop(reason)
    state = ledger.last_state(file_name)

    if not dry_run:
        unknown = [rid for rid, rec in state.items() if rec.get("result") in L.UNKNOWN]
        if unknown:
            lines = [
                f"제출 여부가 불명인 행이 있어 시작하지 않습니다: {', '.join(unknown)}",
                "재단 쪽에서 실제 접수 여부를 확인한 뒤, 행마다 아래 두 줄 중 맞는 것을 log/submissions.jsonl 끝에 추가하세요.",
            ]
            for rid in unknown:
                lines.append(f"  [row_id {rid}] 들어갔다면:   {L.manual_line(file_name, rid, L.MANUAL_SUBMITTED)}")
                lines.append(f"  [row_id {rid}] 안 들어갔다면: {L.manual_line(file_name, rid, L.MANUAL_NOT_SUBMITTED)}")
            raise Stop("\n".join(lines))

    todo = batch.respondents
    if not dry_run:
        skipped = [r.row_id for r in todo if state.get(r.row_id, {}).get("result") in L.DONE]
        if skipped:
            log.info("이미 제출된 행 %d개 건너뜀: %s", len(skipped), ", ".join(skipped))
        todo = [r for r in todo if r.row_id not in skipped]
    if not todo:
        log.info("처리할 행이 없습니다.")
        return

    shots = evidence_dir(evidence_root, batch.file, dry_run=dry_run)
    shots.mkdir(parents=True, exist_ok=True)
    url = f"{cfg.run['base_url'].rstrip('/')}/v/{form.form_id}"
    submit_path = f"/api/response/{form.form_id}/submit"
    timeout = int(cfg.run.get("timeout_ms", 20000))
    submit_timeout = int(cfg.run.get("submit_timeout_ms", 30000))
    headless = bool(cfg.run.get("headless", True)) and not headed

    log.info("%s %s: %d행, 폼 %s(%s)", "dry-run" if dry_run else "submit", file_name, len(todo), form.name, url)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=headless,
            slow_mo=int(cfg.run.get("slow_mo_ms", 0)),
            executable_path=cfg.run.get("chromium_executable") or None,
        )
        try:
            for n, r in enumerate(todo, start=1):
                log.info("[%d/%d] row_id %s", n, len(todo), r.row_id)
                # 행마다 새 컨텍스트: 폼의 "브라우저에 저장" 임시저장이 다음 사람에게 새지 않게
                context = browser.new_context(viewport=cfg.run.get("viewport"), locale="ko-KR")
                context.set_default_timeout(timeout)
                page = context.new_page()
                clicked = False
                try:
                    page.goto(url, wait_until="load")
                    _fill_all_pages(page, form, r, cfg, shots, drift=(n == 1))
                    submit_btn = _button(page, cfg.ui["submit_button"])
                    page.screenshot(path=str(shots / f"{_safe(r.row_id)}_before_submit.png"), full_page=True)
                    if dry_run:
                        log.info("  dry-run: 제출 직전까지 완료")
                        continue

                    ledger.append(file_name, r.row_id, L.SUBMITTING)
                    with page.expect_response(
                        lambda resp: resp.request.method == "POST" and urlparse(resp.url).path.endswith(submit_path),
                        timeout=submit_timeout,
                    ) as resp_info:
                        clicked = True
                        submit_btn.click()
                    resp = resp_info.value
                    if resp.status != 200:
                        # 실패 응답의 본문은 읽지 않는다. 화면이 넘어가는 중에 본문을 읽으면 Playwright가 멈출 수 있다.
                        raise Stop(f"제출 응답이 성공이 아닙니다: status={resp.status}")
                    response_id, id_source = _json_response_id(resp), "submit 응답"
                    if not response_id:
                        # 페이지가 보낸 제출 요청 본문. 이미 브라우저가 보낸 값이라 페이지 이동과 경쟁하지 않는다.
                        try:
                            response_id, id_source = _find_response_id(resp.request.post_data_json), "submit 요청"
                        except Exception:
                            pass
                    if not response_id:
                        raise Stop("제출 응답은 200이지만 responseId를 확인하지 못했습니다.")
                    page.wait_for_url(re.compile(rf"/success/{re.escape(form.form_id)}"), timeout=submit_timeout)
                    page.screenshot(path=str(shots / f"{_safe(r.row_id)}_success.png"), full_page=True)
                    ledger.append(file_name, r.row_id, L.SUCCESS, response_id=response_id, response_id_source=id_source)
                    log.info("  제출 성공: responseId %s (%s에서 읽음)", response_id, id_source)
                except BaseException as e:  # KeyboardInterrupt 포함: 어떤 경우든 기록하고 정지
                    try:
                        page.screenshot(path=str(shots / f"{_safe(r.row_id)}_error.png"), full_page=True)
                    except Exception:
                        pass
                    if not dry_run:
                        result = L.FAILED_AFTER_CLICK if clicked else L.FAILED_BEFORE_CLICK
                        ledger.append(file_name, r.row_id, result, error=f"{type(e).__name__}: {e}"[:2000])
                    if isinstance(e, Stop):
                        raise
                    raise Stop(f"row_id {r.row_id}에서 오류: {type(e).__name__}: {e}") from e
                finally:
                    context.close()
        finally:
            browser.close()
