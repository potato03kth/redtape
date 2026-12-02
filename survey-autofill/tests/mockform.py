"""테스트용 로컬 가짜 폼 서버.

화면 구조는 실제 왈라 폼(아동 폼 HAR을 오프라인으로 재현해 본 것)을 그대로 따른다:
field_container_{uuid} 안의 h3 질문, "* 필수 입력" 문구, role=radio/checkbox 버튼과 aria-checked,
객관식 안의 '직접입력' 칸. 제출 흐름(GET responseId → POST submit → /success)도 흉내 낸다.

mode
  ok             정상
  fast_redirect  제출 응답 직후 바로 이동(응답 본문을 못 읽는 경우 재현)
  server_error   submit이 500
  no_success     submit은 200인데 success 페이지로 가지 않음
  no_id          submit이 200이고 success로 가지만 요청·응답 어디에도 responseId가 없음
  error_redirect submit이 500인데도 화면은 success로 넘어감(화면만 믿으면 안 되는 경우)

drift (재단이 폼을 바꾼 경우 재현)
  option    보기 문구가 바뀜          question  질문 문구가 바뀜
  required  선택 문항이 필수로 바뀜    custom    직접입력 칸이 없어짐
  missing   문항이 없어짐             order     보기 순서가 바뀜
  dead      보기를 눌러도 선택되지 않음(화면이 고장 난 경우)
"""

from __future__ import annotations

import json
import threading
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FORM_ID = "TESTFORM"

QUESTIONS = [
    # (page, name, question, type, options, required)   화면의 uuid는 "u-" + name
    (1, "place", "교육 장소는 어디입니까?", "text", [], True),
    (1, "region", "지역을 골라 주세요", "choice", ["① 서울", "⑤ 광주", "⑥ 대구"], True),
    (1, "kind", "시설 유형을 골라 주세요", "custom", ["① 아파트", "② 도서관"], True),       # '직접입력' 칸이 더 있는 객관식
    (1, "prog", "테스트 프로그램에서 참여한 수업을 골라 주세요", "checkbox", ["(가)풍선", "(나)전기", "(다)슬라임"], True),
    (1, "sex", "성별은?", "choice", ["남자", "여자"], True),
    (2, "s1", "수업이 재미있었다", "choice", ["매우 그렇다", "그렇다", "보통이다", "그렇지 않다"], True),
    (2, "s2", "다시 참여하고 싶다", "choice", ["매우 그렇다", "그렇다", "보통이다", "그렇지 않다"], True),
    (2, "memo", "하고 싶은 말", "textarea", [], False),
]

_HIDDEN = 'aria-hidden="true" tabindex="-1" style="position:absolute;opacity:0;pointer-events:none"'


def _field_html(name: str, q: str, typ: str, opts: list[str], required: bool) -> str:
    u = f"u-{name}"
    if typ == "text":
        body = f'<input placeholder="답변을 입력해주세요" id="field_{u}" type="text" value="" name="{u}">'
    elif typ == "textarea":
        body = f'<textarea name="{u}" id="field_{u}" placeholder="답변을 입력해주세요"></textarea>'
    elif typ == "checkbox":
        items = "".join(
            f'<label for="{u}_field_option_{i}"><span>{escape(o)}</span>'
            f'<button type="button" role="checkbox" aria-checked="false" value="on" id="{u}_field_option_{i}"></button>'
            f'<input {_HIDDEN} type="checkbox" value="on"></label>' for i, o in enumerate(opts))
        body = f'<div name="{u}" id="field_{u}" role="group"><div>{items}</div></div>'
    else:
        items = "".join(
            f'<label for="{u}_option_{i}"><label for="{u}_option_{i}">{escape(o)}</label>'
            f'<button type="button" role="radio" aria-checked="false" value="{escape(o)}" id="{u}_option_{i}"></button>'
            f'<input {_HIDDEN} type="radio" value="{escape(o)}"></label>' for i, o in enumerate(opts))
        if typ == "custom":
            items += '<input placeholder="직접입력" aria-label="직접입력" type="text" value="">'
        body = f'<div role="radiogroup" id="field_{u}">{items}</div>'
    mark = "<p>* 필수 입력</p>" if required else ""
    return (f'<div id="field_container_{u}"><div>{mark}<div>'
            f'<label id="field_{u}_label" for="field_{u}"><div><h3>{escape(q)}</h3></div></label>{body}</div></div></div>')


def page_html(drift: str | None = None) -> str:
    pages: dict[int, list[str]] = {1: [], 2: []}
    for page, name, q, typ, opts, required in QUESTIONS:
        if drift == "option" and name == "s2":
            opts = opts[:-1] + ["전혀 그렇지 않다"]
        if drift == "order" and name == "s2":
            opts = opts[::-1]
        if drift == "question" and name == "s1":
            q = "수업이 즐거웠다"
        if drift == "required" and name == "memo":
            required = True
        if drift == "custom" and name == "kind":
            typ = "choice"
        if drift == "missing" and name == "sex":
            continue
        pages[page].append(_field_html(name, q, typ, opts, required))
    p1 = "".join(pages[1]) + '<button type="button" id="next">다음 →</button>'
    p2 = "".join(pages[2]) + '<button type="button" id="sb"><span>제출하기</span></button>'
    names = json.dumps([q[1] for q in QUESTIONS])
    return f"""<!doctype html><html><head><meta charset="utf-8">
<style>label{{display:block}} button[role]{{width:16px;height:16px;border-radius:50%}} [aria-checked=true]{{background:#06c}}</style>
</head><body><form onsubmit="return false">
<section id="p1">{p1}</section><section id="p2" hidden>{p2}</section></form>
<script>
for (const b of document.querySelectorAll('[role=radio]')) b.onclick = () => {{
  if (window.DRIFT === 'dead') return;
  for (const x of b.closest('[role=radiogroup]').querySelectorAll('[role=radio]')) x.setAttribute('aria-checked', String(x === b));
}};
for (const b of document.querySelectorAll('[role=checkbox]')) b.onclick = () =>
  b.setAttribute('aria-checked', String(b.getAttribute('aria-checked') !== 'true'));
next.onclick = () => {{ p1.hidden = true; p2.hidden = false; }};
sb.onclick = async () => {{
  const g = await (await fetch('/api/response/{FORM_ID}/responseId')).json();
  const answers = {{}};
  for (const n of {names}) {{
    const c = document.getElementById('field_container_u-' + n);
    if (!c) continue;
    const picked = [...c.querySelectorAll('[aria-checked=true]')].map(b => b.closest('label').textContent);
    const box = c.querySelector('[id="field_u-' + n + '"]');
    answers[n] = picked.length > 1 ? picked : picked.length ? picked[0] : ('value' in box ? box.value : null);
  }}
  const r = await fetch('/api/response/{FORM_ID}/submit', {{method: 'POST', body: JSON.stringify(window.MODE === 'no_id' ? {{answers}} : {{responseId: g.responseId, answers}})}});
  if (!r.ok && window.MODE !== 'error_redirect') return;
  if (!r.ok) {{ location.href = '/success/{FORM_ID}'; return; }}
  const j = await r.json();
  if (window.MODE !== 'fast_redirect') await new Promise(z => setTimeout(z, 300));
  if (window.MODE !== 'no_success') location.href = '/success/{FORM_ID}';
}};
</script></body></html>"""


class MockForm:
    def __init__(self):
        self.mode = "ok"
        self.drift: str | None = None
        self.submissions: list[dict] = []
        self._n = 0
        outer = self

        class H(BaseHTTPRequestHandler):
            def _send(self, code, body, ct="application/json"):
                b = body.encode()
                self.send_response(code)
                self.send_header("Content-Type", ct)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                if self.path == f"/api/response/{FORM_ID}/responseId":
                    outer._n += 1
                    self._send(200, json.dumps({"responseId": f"RID{outer._n:04d}"}))
                elif self.path.startswith(f"/v/{FORM_ID}"):
                    html = page_html(outer.drift).replace(
                        "<script>", f"<script>window.MODE={json.dumps(outer.mode)};window.DRIFT={json.dumps(outer.drift)};", 1)
                    self._send(200, html, "text/html; charset=utf-8")
                elif self.path.startswith(f"/success/{FORM_ID}"):
                    self._send(200, "<h1>제출 완료</h1>", "text/html; charset=utf-8")
                else:
                    self._send(404, "{}")

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                if self.path != f"/api/response/{FORM_ID}/submit":
                    return self._send(404, "{}")
                if outer.mode in ("server_error", "error_redirect"):
                    return self._send(500, json.dumps({"error": "boom"}))
                outer.submissions.append(body)
                if outer.mode == "no_id":
                    return self._send(200, json.dumps({"data": {}}))
                self._send(200, json.dumps({"data": {"responseId": body.get("responseId")}}))

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
