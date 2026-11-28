r"""멀티 에이전트 E2E (실제 GPT API 호출). AUTH_MODE=mock 백엔드 + MOCK 데이터 플랫폼(문서)을 띄운 상태에서 실행한다.

    .\.venv\Scripts\python.exe tests\e2e_multi_agent.py
"""
from _common import PREFIX, Client, check, cleanup, register_connector, wait_backend

wait_backend()
admin, user_a, user_a2, user_b = Client("admin"), Client("user_a"), Client("user_a2"), Client("user_b")
cleanup(admin)
DOCS = PREFIX + "dpm"
DOC_TOOLS = [f"{DOCS}__search_documents", f"{DOCS}__read_document"]

try:
    # 문서는 데이터 플랫폼에서만: 테스트용 문서 커넥터
    c = register_connector(admin, {"name": DOCS, "display_name": "문서(테스트)", "type": "openapi",
                                        "url": "http://127.0.0.1:9203/documents/openapi.json",
                                        "identity_secret_env": "MOCK_DP_IDENTITY_SECRET"})
    check(c["status"] == "ok", f"데이터 플랫폼 문서 커넥터 ({c['status']} {c['status_message']})")
    calc = user_a.post("/agents", json={
        "name": PREFIX + "계산 전문", "visibility": "public", "tools": ["calculator"],
        "description": "숫자 계산만 담당합니다. 계산식을 받으면 계산기 도구로 정확히 계산합니다.",
        "system_prompt": "계산은 반드시 calculator 도구로 한다. 결과 숫자만 짧게 답한다."}).json()
    rules = user_a.post("/agents", json={
        "name": PREFIX + "규정 확인", "visibility": "public", "tools": DOC_TOOLS, "doc_collections": ["standards"],
        "description": "회사 표준 문서(정보보안·개인정보 등)에서 규정 내용을 찾아 답합니다. 계산은 하지 않습니다.",
        "system_prompt": "규정은 문서 검색 도구로 확인하고 근거 문서 ID 를 밝힌다. 짧게 답한다."}).json()
    check("id" in calc and "id" in rules, "테스트 에이전트 2개 생성 (계산 / 규정)")

    # ---------- 여러 에이전트를 순서대로: 규정 확인 → 그 값으로 계산 ----------
    r = user_a2.post("/orchestrate", json={
        "message": "회사 표준 문서에서 보안사고를 발견하면 몇 분 안에 신고해야 하는지 확인하고, "
                   "그 분(minute) 값에 37을 곱한 값을 계산해줘."})
    check(r.status_code == 200, f"POST /orchestrate 200 ({r.status_code} {r.text[:200]})")
    r = r.json()
    ok = [s for s in r["steps"] if s["status"] == "success"]
    agents_used = {s["agent_name"] for s in ok}
    check(len(agents_used) >= 2, f"에이전트 2개 이상에 위임: {sorted(agents_used)}")
    check(any("calculator" in s["tools_called"] for s in ok)
          and any(t.endswith("__search_documents") or t.endswith("__read_document") for s in ok for t in s["tools_called"]),
          "규정 에이전트는 데이터 플랫폼 문서 도구, 계산 에이전트는 계산기 사용")
    calc_step = next(s for s in ok if "calculator" in s["tools_called"])
    check("30" in calc_step["task"], f"앞 결과(30분)를 다음 에이전트 작업 지시에 넘김: {calc_step['task'][:60]}")
    check("1110" in r["answer"].replace(",", ""), f"종합 답변에 최종 값 1110: {r['answer'][:80]}")
    u = r["usage"]
    check(u["orchestrator_tokens"] > 0 and u["agent_tokens"] > 0 and u["total_tokens"] == u["orchestrator_tokens"] + u["agent_tokens"],
          f"토큰 집계: 오케스트레이터 {u['orchestrator_tokens']} + 에이전트 {u['agent_tokens']}")
    oid = r["orchestration_id"]

    # ---------- 이어서 묻기 (맥락 유지) ----------
    r2 = user_a2.post("/orchestrate", json={"message": "방금 최종 값에 2를 더하면?", "orchestration_id": oid}).json()
    check(r2["orchestration_id"] == oid and r2["turn"] == 2 and "1112" in r2["answer"].replace(",", ""),
          f"같은 작업에서 이어서 묻기 (2번째 요청): {r2['answer'][:60]}")

    d = user_a2.get(f"/orchestrations/{oid}").json()
    check(len(d["turns"]) == 2 and len(d["turns"][0]["steps"]) >= 2 and d["turns"][0]["answer"] and d["status"] == "success",
          "작업 상세: 요청별 답변·협업 과정")
    check(any(o["id"] == oid for o in user_a2.get("/orchestrations").json()), "내 작업 목록에 표시")
    check(user_b.get(f"/orchestrations/{oid}").status_code == 404 and admin.get(f"/orchestrations/{oid}").status_code == 404,
          "다른 사람·관리자도 남의 작업은 볼 수 없음")
    check(user_b.post("/orchestrate", json={"message": "이어서", "orchestration_id": oid}).status_code == 404,
          "남의 작업에 이어서 요청 불가")
    delegated = user_a2.get("/conversations", params={"source": "delegated"}).json()
    check({s["conversation_id"] for s in d["turns"][0]["steps"]} <= {c["id"] for c in delegated},
          "에이전트별 실행은 요청자 대화(source=delegated)로 남음")

    logs = admin.get("/audit-logs", params={"action": "orchestrate", "limit": 10}).json()
    mine = next((l for l in logs if l["target_id"] == str(oid) and l["detail"]["turn"] == 1), None)
    check(mine and mine["tokens"] > 0 and len(mine["detail"]["agents"]) >= 2 and "message" not in mine["detail"],
          "감사 로그 orchestrate: 토큰·참여 에이전트 기록, 요청 본문은 저장 안 함")

    # ---------- 스케줄: 에이전트 미지정 = 멀티 에이전트 ----------
    s = user_a2.post("/schedules", json={"name": PREFIX + "멀티", "schedule_type": "daily", "daily_time": "08:00",
                                         "prompt": "회사 표준 문서에서 보안사고 신고 기한(분)을 확인하고 그 값의 두 배를 계산해줘",
                                         "enabled": False}).json()
    run = user_a2.post(f"/schedules/{s['id']}/run").json()
    check(run["status"] == "success" and run["orchestration_id"] and run["agent_name"] and "60" in (run["reply_preview"] or ""),
          f"스케줄 실행 → 멀티 에이전트 ({run['status']}, 참여: {run['agent_name']})")

    # ---------- 토큰 한도 ----------
    uid = next(u["id"] for u in admin.get("/users").json() if u["username"] == "user_a2")
    admin.patch(f"/users/{uid}", json={"daily_token_limit": 1})
    try:
        check(user_a2.post("/orchestrate", json={"message": "안녕"}).status_code == 429, "토큰 한도 초과 → 429")
    finally:
        admin.patch(f"/users/{uid}", json={"daily_token_limit": None})

    check(user_a2.delete(f"/orchestrations/{oid}").status_code == 204 and user_a2.get(f"/orchestrations/{oid}").status_code == 404,
          "작업 삭제")
finally:
    cleanup(admin)
