"""검수(뮤테이션 테스트): 검증·안전장치를 하나씩 일부러 망가뜨리고, 테스트가 실패하는지 확인한다.

    python tests/mutation_check.py        # 약 10분. 프로젝트를 임시 폴더에 복사해서 돌리므로 원본은 건드리지 않는다

"!! 못 잡음"이 나오면 그 안전장치를 지키는 테스트가 없다는 뜻이다. 테스트를 보강한다.
안전장치를 새로 넣으면 여기에도 한 줄 추가한다.
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAST = ["tests/test_preprocess.py", "tests/test_schema.py", "tests/test_ledger.py", "tests/test_debugcfg.py"]
FLOW = ["tests/test_flow.py"]
M = [
 ("정확 일치 대신 앞뒤 공백 무시", "src/preprocess.py", "if f.allowed and v not in f.allowed:", "if f.allowed and v.strip() not in f.allowed:", FAST),
 ("보이지 않는 문자 무시", "src/preprocess.py", "if f.allowed and v not in f.allowed:", "if f.allowed and v.replace('\\u200b','').replace('\\u00a0',' ') not in f.allowed:", FAST),
 ("기관명 목록 검사 끔", "src/preprocess.py", "if f.allowed and v not in f.allowed:", "if f.options and v not in f.options:", FAST),
 ("필수 문항 검사 끔", "src/preprocess.py", "            if f.required:\n                out.append", "            if False:\n                out.append", FAST),
 ("row_id 중복 검사 끔", "src/preprocess.py", "            if rid in seen:", "            if False:", FAST),
 ("row_id 빈칸 검사 끔", "src/preprocess.py", "            if rid is None:\n                problems.append", "            if rid is None and False:\n                problems.append", FAST),
 ("모르는 머리글 허용", "src/preprocess.py", "            elif h not in people_fields:", "            elif False:", FAST),
 ("빠진 머리글 허용", "src/preprocess.py", "            if k not in header:", "            if False:", FAST),
 ("수업정보 모르는 항목 허용", "src/preprocess.py", "            if key not in info_fields:\n                problems.append", "            if key not in info_fields:\n                continue\n                problems.append", FAST),
 ("셀 값 앞뒤 공백 자동 제거", "src/preprocess.py", "    s = str(v)\n", "    s = str(v).strip()\n", FAST),
 ("예외 응답이 기본값을 못 덮음", "src/preprocess.py", "                if v is not None:\n                    answers[h] = v", "                if v is not None and answers.get(h) is None:\n                    answers[h] = v", FAST),
 ("합성 표시 무시", "src/preprocess.py", "    synthetic = SYNTHETIC_SHEET in wb.sheetnames\n", "    synthetic = False\n", FAST),
 ("합성 row_id 표시 무시", "src/preprocess.py", "    synthetic = synthetic or any(", "    synthetic = synthetic and any(", FAST),
 ("config TODO 검사 끔", "src/schema.py", "    if todos:\n", "    if False:\n", FAST),
 ("채워지지 않은 {프로그램명} 허용", "src/schema.py", "    if missing:\n", "    if False:\n", FAST),
 ("default가 보기에 없어도 허용", "src/schema.py", "            if not f.is_choice or f.default not in f.options:", "            if False:", FAST),
 ("합성 데이터 제출 차단 끔", "src/submit.py", "    if batch.synthetic and host not in LOCAL_HOSTS:", "    if False:", FAST),
 ("완료 행 건너뛰기 끔", "src/submit.py", "        skipped = [r.row_id for r in todo if state.get(r.row_id, {}).get(\"result\") in L.DONE]", "        skipped = []", FLOW),
 ("결과 불명 행 차단 끔", "src/submit.py", "        unknown = [rid for rid, rec in state.items() if rec.get(\"result\") in L.UNKNOWN]", "        unknown = []", FLOW),
 ("drift 검사 끔", "src/submit.py", "        if drift:\n", "        if False:\n", FLOW),
 ("drift: 질문 문구 비교 생략", "src/submit.py", "    if seen_q != [_norm(f.question)]:", "    if False:", FLOW),
 ("drift: 필수 여부 비교 생략", "src/submit.py", "    if required != f.required:", "    if False:", FLOW),
 ("drift: 보기 비교 생략", "src/submit.py", "    if seen != f.options:", "    if False:", FLOW),
 ("drift: 보기 순서 무시", "src/submit.py", "    if seen != f.options:", "    if sorted(seen) != sorted(f.options):", FLOW),
 ("drift: 직접입력 칸 비교 생략", "src/submit.py", "    if custom != f.custom_input:", "    if False:", FLOW),
 ("drift: 없어진 문항 무시", "src/submit.py", "        except Stop as e:\n            problems.append(str(e))\n    if problems:", "        except Stop as e:\n            pass\n    if problems:", FLOW),
 ("클릭 후 선택 확인 생략", "src/submit.py", "    if checked != [want]:", "    if False:", FLOW),
 ("success 페이지 확인 생략", "src/submit.py", "                    page.wait_for_url(re.compile(rf\"/success/{re.escape(form.form_id)}\"), timeout=submit_timeout)", "                    pass", FLOW),
 ("제출 응답 상태 확인 생략", "src/submit.py", "                    if resp.status != 200:\n", "                    if False:\n", FLOW),
 ("responseId 확인 생략", "src/submit.py", "                    if not response_id:\n                        raise Stop(\"제출 응답은", "                    if False:\n                        raise Stop(\"제출 응답은", FLOW),
 ("실패 후 다음 행 계속", "src/submit.py", "                    if isinstance(e, Stop):\n                        raise\n                    raise Stop(", "                    if True:\n                        continue\n                    raise Stop(", FLOW),
 ("제출 전 원장 기록 생략", "src/submit.py", "                    ledger.append(file_name, r.row_id, L.SUBMITTING)\n", "", FLOW),
 ("run 확인 단어 무시", "main.py", "        ok = answer == CONFIRM_WORD", "        ok = True", FLOW),
 ("dry-run 없이 submit 허용", "main.py", "    if args.cmd == \"submit\" and not app.proc.last_ok(batch.file.name, \"dry-run\"):", "    if False:", FLOW),
]


def main() -> int:
    tmp = Path(tempfile.mkdtemp()) / "proj"
    shutil.copytree(ROOT, tmp, ignore=shutil.ignore_patterns("입력자료", "log", "evidence", ".venv", "__pycache__", ".pytest_cache"))
    survived = 0
    for name, f, a, b, tests in M:
        p = tmp / f
        orig = p.read_text(encoding="utf-8")
        if orig.count(a) != 1:
            print(f"?? 적용 실패: {name} (코드가 바뀌었으면 이 줄을 고친다)")
            survived += 1
            continue
        p.write_text(orig.replace(a, b), encoding="utf-8")
        try:
            r = subprocess.run([sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", *tests],
                               cwd=tmp, capture_output=True, text=True, timeout=900)
            caught = r.returncode != 0
        except subprocess.TimeoutExpired:
            caught = True  # 멈춰서 시간 초과도 실패로 드러난 것
        finally:
            p.write_text(orig, encoding="utf-8")
        survived += not caught
        print(("잡힘     " if caught else "!! 못 잡음 ") + name, flush=True)
    print(f"\n{len(M)}개 중 {len(M) - survived}개 잡힘")
    shutil.rmtree(tmp.parent, ignore_errors=True)
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
