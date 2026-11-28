r"""실행 엔진 E2E (실제 GPT API 호출): 실행 추적·피드백, 실행 전 사람 승인, 응답 스트리밍, 멀티 에이전트 동시 위임,
웹훅 쓰기 도구 차단 설정. AUTH_MODE=mock 백엔드를 띄운 상태에서 실행한다.

    .\.venv\Scripts\python.exe tests\e2e_runtime.py

동시 위임은 PostgreSQL 에서만 켜진다 (SQLite 는 순차). SQLite 백엔드면 해당 항목은 순차 실행으로 확인한다.
"""
import io
import json

import docx
import openpyxl
import requests

from _common import B, PREFIX, Client, check, cleanup, wait_backend

wait_backend()
admin, user_a, user_a2, user_b = Client("admin"), Client("user_a"), Client("user_a2"), Client("user_b")
cleanup(admin)


def sse(client: Client, path: str, body: dict) -> list[dict]:
    with requests.post(f"{B}{path}", headers=client.h, json={**body, "stream": True}, stream=True, timeout=300) as r:
        assert r.headers.get("content-type", "").startswith("text/event-stream"), r.text[:200]
        return [json.loads(line[6:]) for line in r.iter_lines(decode_unicode=True) if line and line.startswith("data: ")]


def new_conv(client: Client, agent_id: int) -> int:
    return client.post("/conversations", json={"agent_id": agent_id}).json()["id"]


try:
    calc = user_a.post("/agents", json={
        "name": PREFIX + "계산", "visibility": "public", "tools": ["calculator"],
        "description": "숫자 계산 전문. 계산식을 받으면 계산기 도구로 정확히 계산합니다.",
        "system_prompt": "계산은 반드시 calculator 도구로 한다. 결과를 짧게 답한다."}).json()
    clock = user_a.post("/agents", json={
        "name": PREFIX + "시각", "visibility": "public", "tools": ["get_current_time"],
        "description": "현재 날짜·시각 확인 전문. 계산은 하지 않습니다.",
        "system_prompt": "현재 시각은 반드시 get_current_time 도구로 확인한다. 짧게 답한다."}).json()
    check("id" in calc and "id" in clock, "테스트 에이전트 2개 (계산 / 시각)")

    # ---------- 실행 추적 · 피드백 ----------
    conv = new_conv(user_a2, calc["id"])
    r = user_a2.post(f"/conversations/{conv}/chat", json={"message": "123 곱하기 45 는?"}).json()
    check(r["status"] == "success" and r["run_id"] and "5535" in r["reply"].replace(",", ""), f"채팅 응답에 실행 추적 ID ({r['run_id']})")
    run = user_a2.get(f"/runs/{r['run_id']}").json()
    kinds = [e["kind"] for e in run["events"]]
    tool_ev = next(e for e in run["events"] if e["kind"] == "tool")
    check(run["status"] == "success" and kinds[0] == "llm" and "tool" in kinds and run["elapsed_ms"] > 0
          and run["prompt_tokens"] > 0 and tool_ev["arguments"] and "5535" in tool_ev["result_preview"],
          f"추적: 모델 호출·도구 실행 단계, 시간·토큰, 도구 인자·결과 ({kinds})")
    msgs = user_a2.get(f"/conversations/{conv}/messages").json()
    check(msgs[-1]["role"] == "assistant" and msgs[-1]["run_id"] == r["run_id"], "최종 답변 메시지에 실행 추적 ID")
    seen = admin.get(f"/runs/{r['run_id']}").json()
    check(seen["user"] == "user_a2" and not seen["is_mine"] and seen["conversation_id"] is None
          and all(not ({"arguments", "result_preview", "task"} & set(e)) for e in seen["events"]),
          "관리자: 남의 추적은 메타데이터만 (도구 인자·결과 없음)")
    check(user_b.get(f"/runs/{r['run_id']}").status_code == 404, "다른 사용자는 추적 조회 불가")
    check(user_b.post(f"/runs/{r['run_id']}/feedback", json={"rating": 1}).status_code == 404
          and admin.post(f"/runs/{r['run_id']}/feedback", json={"rating": 1}).status_code == 404, "피드백은 본인만")
    fb = user_a2.post(f"/runs/{r['run_id']}/feedback", json={"rating": -1, "comment": "계산 과정을 보여주면 좋겠음"}).json()
    check(fb["rating"] == -1 and fb["feedback_comment"], "👎 + 의견 저장")
    check(user_a2.post(f"/runs/{r['run_id']}/feedback", json={"rating": 2}).status_code == 422, "평가 값은 1/-1 만")
    lst = admin.get("/feedback", params={"rating": -1}).json()
    check(any(x["run_id"] == r["run_id"] and x["comment"] and x["agent_name"] == calc["name"] for x in lst),
          "관리자 피드백 목록 (👎·의견·에이전트)")
    check(user_a.get("/feedback").status_code == 403, "피드백 목록은 관리자만")
    d = admin.get("/dashboard", params={"days": 1}).json()
    check(d["kpis"]["feedback_down"] >= 1 and any(x["agent"] == calc["name"] for x in d["feedback_by_agent"]),
          "대시보드: 피드백 집계")

    # ---------- 응답 스트리밍 ----------
    conv = new_conv(user_a2, calc["id"])
    events = sse(user_a2, f"/conversations/{conv}/chat", {"message": "17 곱하기 23 을 계산하고 한 문장으로 설명해줘"})
    types = [e["type"] for e in events]
    done = events[-1]
    text = "".join(e["text"] for e in events if e["type"] == "delta")
    check(types[0] == "start" and "tool_start" in types and "tool_end" in types and types.count("delta") > 1
          and done["type"] == "done", f"스트리밍 이벤트: start → 도구 → 글자 조각 {types.count('delta')}개 → done")
    check("391" in done["reply"] and done["reply"] in text and done["run_id"] == events[0]["run_id"],
          "스트리밍으로 받은 글자 = 최종 답변, 실행 추적 동일")
    check(user_a2.get(f"/conversations/{conv}/messages").json()[-1]["content"] == done["reply"], "스트리밍 답변도 대화에 저장")
    r = requests.post(f"{B}/conversations/{conv}/chat", headers=user_b.h, json={"message": "x", "stream": True})
    check(r.status_code == 404, "스트리밍도 시작 전 권한 오류는 HTTP 오류 (남의 대화 404)")

    # ---------- 실행 전 사람 승인 ----------
    check(user_a.patch("/tool-policies/calculator", json={"requires_approval": True}).status_code == 403, "승인 필요 설정은 관리자만")
    admin.patch("/tool-policies/calculator", json={"requires_approval": True})
    check(next(t for t in user_a2.get("/tools").json() if t["name"] == "calculator")["requires_approval"], "도구 목록에 승인 필요 표시")
    conv = new_conv(user_a2, calc["id"])
    r = user_a2.post(f"/conversations/{conv}/chat", json={"message": "99 곱하기 3 계산해줘"}).json()
    ap = r["pending_approvals"]
    check(r["status"] == "awaiting_approval" and len(ap) == 1 and ap[0]["tool"] == "calculator" and not r["steps"]
          and ap[0]["arguments"], f"승인 필요 도구 → 실행하지 않고 승인 대기 ({ap[0]['arguments'] if ap else None})")
    check(user_a2.get(f"/conversations/{conv}/approvals").json()[0]["id"] == ap[0]["id"], "승인 대기 목록 조회")
    check(user_a2.post(f"/conversations/{conv}/chat", json={"message": "다른 질문"}).status_code == 409, "승인 대기 중 새 메시지 → 409")
    check(user_b.post(f"/conversations/{conv}/approvals/{ap[0]['id']}", json={"decision": "approve"}).status_code == 404,
          "남의 승인 요청은 결정 불가")
    r = user_a2.post(f"/conversations/{conv}/approvals/{ap[0]['id']}", json={"decision": "approve"}).json()
    check(r["approval"]["status"] == "approved" and r["approval"]["result_preview"] == "297" and "297" in r["chat"]["reply"],
          "승인 → 도구 실행 → 이어서 답변")
    check(user_a2.post(f"/conversations/{conv}/approvals/{ap[0]['id']}", json={"decision": "approve"}).status_code == 409,
          "이미 처리한 승인 → 409")
    check(user_a2.get(f"/runs/{r['chat']['run_id']}").json()["status"] == "success", "이어서 실행한 답변의 추적")

    conv = new_conv(user_a2, calc["id"])
    r = user_a2.post(f"/conversations/{conv}/chat", json={"message": "7 곱하기 6 계산해줘"}).json()
    events = sse(user_a2, f"/conversations/{conv}/approvals/{r['pending_approvals'][0]['id']}", {"decision": "reject"})
    done = events[-1]
    check(done["type"] == "done" and done["status"] == "success" and not done["steps"],
          f"거부 → 실행하지 않고 이어서 안내 (스트리밍): {done['reply'][:50]!r}")
    run = user_a2.get(f"/runs/{r['run_id']}").json()
    check(any(e["kind"] == "approval" and e.get("status") == "rejected" for e in run["events"]), "추적에 승인 결과 기록")

    r = user_a2.post("/orchestrate", json={"message": "계산 에이전트로 8 곱하기 9 를 계산해줘"}).json()
    blocked = [b for s in r["steps"] for b in s["blocked_tools"]]
    check(r["steps"] and "calculator" in blocked and not any("72" == s["reply"] for s in r["steps"] if "calculator" in s["tools_called"]),
          "멀티 에이전트 위임에서는 승인 필요 도구 제외 (사람에게 물을 수 없음)")

    # ---------- 웹훅: 쓰기(승인 필요) 도구 차단 설정 ----------
    def hook_run(block: bool) -> dict:
        h = user_a.post("/webhooks", json={"name": PREFIX + f"wh{int(block)}", "agent_id": calc["id"],
                                           "block_write_tools": block}).json()
        check(h["block_write_tools"] is block, f"웹훅 생성: 쓰기 도구 차단={block}")
        ev = requests.post(f"{B}/hooks/{h['id']}", params={"wait": "true"}, headers={"X-Webhook-Token": h["token"]},
                           json={"order": "6 곱하기 7"}, timeout=300).json()
        return user_a.get("/runs", params={"conversation_id": ev["conversation_id"]}).json()[0]

    run = hook_run(True)
    check(not any(e["kind"] == "tool" for e in run["events"]),
          "기본(차단): 승인 필요 도구를 쓰지 않음 (웹훅에는 파일 도구도 없음)")
    run = hook_run(False)
    check(any(e["kind"] == "tool" and e["tool"] == "calculator" for e in run["events"])
          and run["status"] == "success", "쓰기 허용 웹훅: 승인 없이 실행")
    admin.patch("/tool-policies/calculator", json={"requires_approval": False})

    # ---------- 멀티 에이전트: 스트리밍 + 독립 작업 동시 실행 ----------
    events = sse(user_a2, "/orchestrate", {"message": "서로 독립된 두 가지를 해줘. ① 계산 에이전트: 123 곱하기 45 "
                                                      "② 시각 에이전트: 지금 날짜와 시각. 두 작업을 한 번에 맡겨."})
    types = [e["type"] for e in events]
    done = events[-1]
    check(types[0] == "start" and "step_start" in types and "step_done" in types and done["type"] == "done"
          and "5535" in done["answer"].replace(",", ""), f"멀티 에이전트 스트리밍: 위임 진행 → 답변 ({types.count('delta')}개 조각)")
    run = user_a2.get(f"/runs/{done['run_id']}").json()
    delegs = [e for e in run["events"] if e["kind"] == "delegate"]
    health = requests.get(f"{B}/health").json()
    parallel = [e for e in delegs if e.get("parallel")]
    check(len(delegs) >= 2 and all(e["run_id"] for e in delegs if e["status"] == "success"),
          f"오케스트레이터 추적: 위임 {len(delegs)}건, 각 에이전트 실행 추적 연결")
    if parallel:
        total = sum(e["elapsed_ms"] for e in parallel)
        llm = sum(e["elapsed_ms"] for e in run["events"] if e["kind"] == "llm")
        check(run["elapsed_ms"] - llm < total, f"독립 작업 동시 실행 (위임 합계 {total}ms > 위임 구간 {run['elapsed_ms'] - llm}ms)")
    else:
        print("INFO 동시 실행 없음 (SQLite 이거나 오케스트레이터가 나눠 맡김) — 순차 실행으로 확인")
    orch = user_a2.get(f"/orchestrations/{done['orchestration_id']}").json()
    check(orch["turns"][-1]["run_id"] == done["run_id"], "작업 상세에 요청별 실행 추적 ID (피드백 대상)")
    check(user_a2.post(f"/runs/{done['run_id']}/feedback", json={"rating": 1}).json()["rating"] == 1, "멀티 에이전트 답변 👍")

    # ---------- 답변으로 Word·Excel 파일 만들기 ----------
    conv = new_conv(user_a2, clock["id"])
    r = user_a2.post(f"/conversations/{conv}/chat", json={
        "message": "사무실 보안 점검 체크리스트(출입문 잠금, CCTV 녹화, PC 화면 잠금) 3개 항목을 표로 정리한 워드 파일로 만들어줘"}).json()
    made = r.get("files") or []
    check(r["status"] == "success" and made and made[0]["kind"] == "docx" and made[0]["filename"].endswith(".docx")
          and "create_word_document" in [s["tool"] for s in r["steps"]],
          f"에이전트에 붙이지 않아도 Word 파일 만들기 ({made and made[0]['filename']})")
    fid = made[0]["id"]
    resp = requests.get(f"{B}/files/{fid}", headers=user_a2.h, timeout=60)
    d = docx.Document(io.BytesIO(resp.content))
    text = " ".join([p.text for p in d.paragraphs] + [c.text for t in d.tables for row in t.rows for c in row.cells])
    check(resp.status_code == 200 and "wordprocessingml" in resp.headers["content-type"]
          and "attachment" in resp.headers["content-disposition"] and "CCTV" in text, "내려받기: 답변 내용이 담긴 실제 Word 파일")
    check(user_b.get(f"/files/{fid}").status_code == 404 and admin.get(f"/files/{fid}").status_code == 404,
          "남의 파일은 관리자도 내려받을 수 없음 (404)")
    check([f["id"] for f in user_a2.get("/files", params={"conversation_id": conv}).json()] == [fid], "대화별 파일 목록")
    user_a2.delete(f"/conversations/{conv}")
    check(user_a2.get(f"/files/{fid}").status_code == 404, "대화를 지우면 그 대화에서 만든 파일도 삭제")

    r = user_a2.post("/orchestrate", json={"message": "계산 에이전트로 12 곱하기 3 과 45 곱하기 6 을 계산하고, "
                                                      "'식'과 '결과' 두 열로 된 엑셀 파일로 정리해줘"}).json()
    made = r.get("files") or []
    check(made and made[0]["kind"] == "xlsx" and r["steps"], f"멀티 에이전트: 에이전트 결과를 모아 오케스트레이터가 Excel 파일 ({made})")
    book = openpyxl.load_workbook(io.BytesIO(requests.get(f"{B}/files/{made[0]['id']}", headers=user_a2.h, timeout=60).content))
    cells = [str(c.value) for ws in book.worksheets for row in ws.iter_rows() for c in row if c.value is not None]
    check(any(v in ("36", "36.0") for v in cells) and any(v in ("270", "270.0") for v in cells), "Excel 파일에 계산 결과 (36, 270)")
    turn = user_a2.get(f"/orchestrations/{r['orchestration_id']}").json()["turns"][-1]
    check([f["id"] for f in turn["files"]] == [made[0]["id"]], "작업 상세의 요청별 파일 목록")

    admin.patch("/tool-policies/create_word_document", json={"enabled": False})
    conv = new_conv(user_a2, clock["id"])
    r = user_a2.post(f"/conversations/{conv}/chat", json={"message": "지금 시각을 워드 파일로 만들어줘"}).json()
    check(not r["files"] and not r["blocked_tools"], "관리자가 파일 도구 중지 → 만들지 않음 (자동 도구라 제외 경고도 없음)")
finally:
    admin.patch("/tool-policies/create_word_document", json={"enabled": True})
    admin.patch("/tool-policies/calculator", json={"requires_approval": False})
    cleanup(admin)
