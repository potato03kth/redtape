"""테스트용 로컬 가짜 폼 서버. 실제 사이트의 제출 흐름(GET responseId → POST submit → /success)을 흉내 낸다.

mode
  ok             정상
  fast_redirect  제출 응답 직후 바로 이동(응답 본문을 못 읽는 경우 재현)
  server_error   submit이 500
  no_success     submit은 200인데 success 페이지로 가지 않음
  no_id          submit이 200이고 success로 가지만 요청·응답 어디에도 responseId가 없음
  error_redirect submit이 500인데도 화면은 success로 넘어감(화면만 믿으면 안 되는 경우)
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FORM_ID = "TESTFORM"

QUESTIONS = [
    # (page, name, question, type, options)
    (1, "place", "교육 장소는 어디입니까?", "text", []),
    (1, "region", "지역을 골라 주세요", "choice", ["① 서울", "⑤ 광주", "⑥ 대구"]),
    (1, "kind", "시설 유형을 골라 주세요", "custom", ["① 아파트", "② 도서관"]),      # '직접 입력' 보기가 더 있는 객관식
    (1, "prog", "테스트 프로그램에서 참여한 수업을 골라 주세요", "checkbox", ["(가)풍선", "(나)전기", "(다)슬라임"]),
    (1, "sex", "성별은?", "choice", ["남자", "여자"]),
    (2, "s1", "수업이 재미있었다", "choice", ["매우 그렇다", "그렇다", "보통이다", "그렇지 않다"]),
    (2, "s2", "다시 참여하고 싶다", "choice", ["매우 그렇다", "그렇다", "보통이다", "그렇지 않다"]),
    (2, "memo", "하고 싶은 말", "text", []),
]


def page_html(drift: bool = False) -> str:
    pages: dict[int, list[str]] = {}
    for page, name, q, typ, opts in QUESTIONS:
        if drift and name == "s2":
            opts = opts[:-1] + ["전혀 그렇지 않다"]
        if typ == "text":
            body = f'<input type="text" name="{name}">'
        elif typ == "checkbox":
            body = "".join(f'<label><input type="checkbox" name="{name}" value="{o}">{o}</label>' for o in opts)
        elif typ == "custom":
            body = "".join(f'<label><input type="radio" name="{name}" value="{o}">{o}</label>' for o in opts)
            body += f'<label><input type="radio" name="{name}" value="__custom">기타</label><input type="text" name="{name}_custom">'
        else:
            body = "".join(f'<label><input type="radio" name="{name}" value="{o}">{o}</label>' for o in opts)
        pages.setdefault(page, []).append(f'<div class="q"><h3>{q}</h3>{body}</div>')
    p1 = "".join(pages[1]) + '<button type="button" id="next">다음 →</button>'
    p2 = "".join(pages[2]) + '<button type="button" id="sb">제출하기</button>'
    names = json.dumps([q[1] for q in QUESTIONS])
    return f"""<!doctype html><html><head><meta charset="utf-8"></head><body><form onsubmit="return false">
<section id="p1">{p1}</section><section id="p2" hidden>{p2}</section></form>
<script>
next.onclick = () => {{ p1.hidden = true; p2.hidden = false; }};
sb.onclick = async () => {{
  const g = await (await fetch('/api/response/{FORM_ID}/responseId')).json();
  const answers = {{}};
  for (const n of {names}) {{
    const checked = [...document.querySelectorAll(`[name="${{n}}"]:checked`)];
    const el = checked[0] || document.querySelector(`input[type=text][name="${{n}}"]`);
    answers[n] = checked.length > 1 ? checked.map(e => e.value) : (el ? el.value : null);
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
        self.drift = False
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
                    html = page_html(outer.drift).replace("<script>", f"<script>window.MODE={json.dumps(outer.mode)};", 1)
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
