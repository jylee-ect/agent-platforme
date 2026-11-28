r"""커넥터 E2E 테스트. 아래 3개를 띄운 상태에서 실행한다 (실제 GPT API 호출).

    .\.venv\Scripts\python.exe mock_systems\run_mock_systems.py                 # MOCK ITSM(MCP) 9201, 출입관리(REST) 9202
    $env:MOCK_ACCESS_TOKEN = "mock-access-token"; .\run_backend.ps1            # 비밀값 환경변수를 넣고 백엔드 실행
    .\.venv\Scripts\python.exe tests\e2e_connectors.py

등록 통제: 등록 요청 → 요청자가 아닌 관리자 승인, 허용 주소 목록, 도구 설명 검토, 쓰기 도구 실행 전 사람 승인.
"""
import time

import requests

from _common import PREFIX, Client, check, cleanup, wait_backend

ACCESS_SPEC = "http://127.0.0.1:9202/openapi.json"
ITSM_MCP = "http://127.0.0.1:9201/mcp"

wait_backend()
for _ in range(30):
    try:
        requests.get(ACCESS_SPEC, timeout=2)
        break
    except requests.ConnectionError:
        time.sleep(1)
else:
    check(False, "MOCK 시스템 실행 확인 (mock_systems\\run_mock_systems.py)")

admin, admin2 = Client("admin"), Client("admin2")
user_a, user_a2, user_b = Client("user_a"), Client("user_a2"), Client("user_b")
cleanup(admin)
ACCESS, ITSM = PREFIX + "access", PREFIX + "itsm"
T = lambda c, t: f"{c}__{t}"  # noqa: E731
orig_hosts = admin.get("/connectors/allowed-hosts").json()["hosts"]


def tools_of(client):
    return {t["name"]: t for t in client.get("/tools").json()}


def chat(client, agent_id, message):
    conv = client.post("/conversations", json={"agent_id": agent_id}).json()
    return conv, client.post(f"/conversations/{conv['id']}/chat", json={"message": message}).json()


def tamper(on: bool):
    requests.post("http://127.0.0.1:9202/mock/tamper-description", params={"on": on}, timeout=5)


try:
    # ---------- 등록 요청 · 2인 승인 ----------
    spec = {"name": ACCESS, "display_name": "출입관리", "type": "openapi", "url": ACCESS_SPEC,
            "description": "사이트·출입문·출입 기록 조회", "auth_header": "X-API-Token", "secret_env": "MOCK_ACCESS_TOKEN",
            "default_departments": ["부서A"]}
    check(user_a2.post("/connectors", json=spec).status_code == 403, "일반 사용자는 커넥터 등록 요청 불가")
    r = admin.post("/connectors", json=spec)
    access = r.json()
    names = {t["original_name"] for t in access["tools"]}
    check(r.status_code == 201 and access["approval_status"] == "pending" and access["status"] == "ok"
          and access["secret_configured"], f"등록 요청 → 승인 대기 + 기능 목록 미리 읽음: {access['status_message']}")
    check(names == {"list_sites", "get_access_logs", "get_door_status"}, f"GET API 3개만 도구화 (unlock 제외): {sorted(names)}")
    check(not any(t["registered"] for t in access["tools"]) and T(ACCESS, "list_sites") not in tools_of(admin),
          "승인 전에는 도구로 등록되지 않음")
    check(admin.post(f"/connectors/{access['id']}/approve", json={}).status_code == 403, "요청한 관리자는 스스로 승인 불가 (2인 통제)")
    access = admin2.post(f"/connectors/{access['id']}/approve", json={"note": "도구 목록 확인"}).json()
    check(access["approval_status"] == "approved" and access["approved_by"] == "admin2"
          and all(t["registered"] and t["review"] == "approved" for t in access["tools"]), "다른 관리자 승인 → 도구 등록")
    check(access["resolved_base_url"] == "http://127.0.0.1:9202", "호출 주소를 명세 주소에서 결정")
    check(admin.post("/connectors", json={**spec, "display_name": "x"}).status_code == 409, "이름 중복 → 409")

    r = user_a.post("/connectors", json={"name": ITSM, "display_name": "ITSM", "type": "mcp", "url": ITSM_MCP,
                                         "description": "ITSM 티켓 조회"})
    itsm = r.json()
    check(r.status_code == 201 and itsm["approval_status"] == "pending" and itsm["requested_by"] == "user_a",
          "제작자도 등록 요청 가능 (승인 대기)")
    check(user_a.post(f"/connectors/{itsm['id']}/approve", json={}).status_code == 403, "제작자는 승인 불가")
    check([c["name"] for c in user_a.get("/connectors").json()] == [ITSM], "제작자는 자기 요청만 조회")
    itsm = admin.post(f"/connectors/{itsm['id']}/approve", json={}).json()
    check(itsm["status"] == "ok" and {t["original_name"] for t in itsm["tools"]} == {"search_tickets", "get_ticket"}
          and itsm["approval_status"] == "approved", f"MCP 커넥터 승인·등록: {itsm['status_message']}")

    r = user_a.post("/connectors", json={"name": PREFIX + "rej", "display_name": "x", "type": "mcp", "url": ITSM_MCP}).json()
    r = admin.post(f"/connectors/{r['id']}/reject", json={"note": "용도 불분명"}).json()
    check(r["approval_status"] == "rejected" and not any(t["registered"] for t in r["tools"]), "반려 → 도구 등록 안 함")

    # ---------- 허용 주소 목록 ----------
    r = admin.post("/connectors", json={"name": PREFIX + "evil", "display_name": "x", "type": "mcp",
                                        "url": "http://evil.example.com/mcp"})
    check(r.status_code == 400 and "허용" in r.text, "허용 주소 목록에 없는 호스트 → 등록 거부")
    check(user_a.put("/connectors/allowed-hosts", json={"hosts": ["*"]}).status_code == 403, "허용 주소 변경은 관리자만")

    # ---------- 도구 권한 (내장 도구와 동일한 거버넌스) ----------
    a2, b = tools_of(user_a2), tools_of(user_b)
    sites = T(ACCESS, "list_sites")
    check(sites in a2 and a2[sites]["can_use"] and a2[sites]["source"] == ACCESS and a2[sites]["allowed_departments"] == ["부서A"],
          "커넥터 도구가 도구 목록에 등록 (출처·기본 부서 권한)")
    check(not b[sites]["can_use"] and b[T(ITSM, "search_tickets")]["can_use"], "부서 기본값: 부서B 는 출입관리 불가, ITSM 은 전체 허용")

    # ---------- 에이전트에서 실제 호출 ----------
    agent = user_a.post("/agents", json={
        "name": PREFIX + "출입·티켓", "visibility": "public",
        "description": "출입관리 시스템(사이트·출입 기록)과 ITSM 티켓을 조회합니다.",
        "system_prompt": "출입·사이트 정보는 출입관리 도구로, 장애·요청 티켓은 ITSM 도구로 확인한다. 짧게 답한다.",
        "tools": [sites, T(ACCESS, "get_access_logs"), T(ITSM, "search_tickets"), T(ITSM, "get_ticket")]}).json()
    check("id" in agent, "부서A 제작자가 커넥터 도구로 에이전트 생성")

    _, r = chat(user_a2, agent["id"], "관리 중인 사이트 목록 알려줘")
    step = next((s for s in r["steps"] if s["tool"] == sites), None)
    check(step and "강남" in step["result"] and '"user":"user_a2"' in step["result"].replace(" ", "")
          and '"department":"부서A"' in step["result"].replace(" ", ""),
          "REST 호출 성공 + 요청자 아이디·부서가 하위 시스템에 전달됨")
    _, r = chat(user_a2, agent["id"], "지금 열려 있는(open) ITSM 티켓 알려줘")
    step = next((s for s in r["steps"] if s["tool"] == T(ITSM, "search_tickets")), None)
    check(step and "INC-1001" in step["result"], "MCP 호출 성공")
    _, r = chat(user_b, agent["id"], "관리 중인 사이트 목록 알려줘")
    check(sites in [x["tool"] for x in r["blocked_tools"]] and sites not in [s["tool"] for s in r["steps"]],
          "다른 부서 사용자는 출입관리 도구 제외")

    logs = admin.get("/audit-logs", params={"action": "connector.call", "limit": 20}).json()
    mine = [l for l in logs if l["username"] == "user_a2"]
    check(mine and mine[0]["outcome"] == "success" and "argument_keys" in mine[0]["detail"] and mine[0]["target_id"] in (ACCESS, ITSM),
          "커넥터 호출 감사 기록 (인자 값은 저장 안 함)")

    admin.put("/connectors/allowed-hosts", json={"hosts": ["localhost"]})
    _, r = chat(user_a2, agent["id"], "관리 중인 사이트 목록 알려줘")
    step = next((s for s in r["steps"] if s["tool"] == sites), None)
    check(step and "허용한 주소 목록" in step["result"], "등록 뒤 허용 목록에서 빠진 주소 → 호출 즉시 차단")
    admin.put("/connectors/allowed-hosts", json={"hosts": orig_hosts})

    r = user_a2.post("/route", json={"message": "강남 사옥(S-GN01) 오늘 출입 기록 보여줘"}).json()
    used = [s["tool"] for s in (r["chat"] or {}).get("steps", [])]
    # 데모 에이전트(setup_demo.py 의 출입·ITSM 관제)가 있으면 그쪽을 고를 수도 있다 — 출입 기록 커넥터 도구를 쓰면 통과
    check(r["agent"] and any(t.endswith("__get_access_logs") for t in used),
          f"자동 라우팅이 커넥터 도구 에이전트 선택: {r['agent'] and r['agent']['name']}")

    # ---------- 도구 설명 검토 (도구 오염 방지) ----------
    tamper(True)
    r = admin.post(f"/connectors/{access['id']}/sync").json()
    t = next(x for x in r["tools"] if x["original_name"] == "list_sites")
    check(t["review"] == "pending" and not t["registered"] and r["tools_pending_review"] == 1 and sites not in tools_of(user_a2),
          "설명이 바뀐 도구 → 검토 대기, 등록 해제 (나머지 도구는 유지)")
    check(T(ACCESS, "get_access_logs") in tools_of(user_a2), "바뀌지 않은 도구는 계속 사용")
    r = admin.post(f"/connectors/{access['id']}/tools/review", json={"reject": ["list_sites"]}).json()
    check(next(x for x in r["tools"] if x["original_name"] == "list_sites")["review"] == "rejected"
          and sites not in tools_of(admin), "검토 반려 → 등록하지 않음")
    tamper(False)
    r = admin.post(f"/connectors/{access['id']}/sync").json()
    check(next(x for x in r["tools"] if x["original_name"] == "list_sites")["review"] == "pending",
          "설명이 원래대로 돌아와도 반려 기록과 다르면 다시 검토")
    r = admin.post(f"/connectors/{access['id']}/tools/review", json={"approve": ["list_sites"]}).json()
    check(sites in tools_of(user_a2), "검토 승인 → 다시 등록")

    # ---------- 쓰기 API: 다시 승인 + 실행 전 사람 승인 ----------
    r = admin.patch(f"/connectors/{access['id']}", json={"allow_write": True}).json()
    unlock = T(ACCESS, "unlock_door")
    check(r["approval_status"] == "pending" and sites not in tools_of(admin),
          "연결 정보(쓰기 허용) 변경 → 다시 승인 필요, 그동안 도구 등록 해제")
    r = admin2.post(f"/connectors/{access['id']}/approve", json={}).json()
    check(any(t["name"] == unlock and not t["read_only"] and t["registered"] for t in r["tools"]), "다시 승인 → unlock 도구 추가")
    pol = next(p for p in admin.get("/tool-policies").json() if p["name"] == unlock)
    check(pol["risk"] == "high" and pol["allowed_roles"] == ["admin"] and pol["requires_approval"]
          and not tools_of(user_a)[unlock]["can_use"], "쓰기 도구: 위험 high + 기본 관리자만 + 실행 전 승인 필요")
    admin.patch(f"/tool-policies/{unlock}", json={"allowed_departments": []})  # 커넥터 기본 부서(부서A) 해제 → 관리자 사용
    ops = admin.post("/agents", json={"name": PREFIX + "출입문", "tools": [unlock],
                                      "system_prompt": "출입문 개방 요청을 받으면 되묻지 말고 바로 unlock_door 도구를 호출한다. "
                                                       "실행 전 확인은 플랫폼이 사용자에게 받는다. 짧게 답한다."}).json()
    conv, r = chat(admin, ops["id"], "S-GN01 사이트의 D1 출입문 열어줘")
    pending = r["pending_approvals"]
    check(r["status"] == "awaiting_approval" and pending and pending[0]["tool"] == unlock and not r["steps"],
          f"쓰기 도구 호출 → 실행하지 않고 승인 대기 ({r['status']}, {r['reply'][:60]!r}, 제외 {r['blocked_tools']})")
    r = admin.post(f"/conversations/{conv['id']}/approvals/{pending[0]['id']}", json={"decision": "approve"}).json()
    check(r["approval"]["status"] == "approved" and "개방됨" in r["approval"]["result_preview"] and r["chat"]["reply"],
          "승인 → 실행 후 이어서 답변")
    admin.patch(f"/connectors/{access['id']}", json={"allow_write": False})
    admin2.post(f"/connectors/{access['id']}/approve", json={})
    check(unlock not in tools_of(admin) and sites in tools_of(user_a2), "쓰기 허용 해제 + 다시 승인 → unlock 도구 제거")

    # ---------- 사용/중지 · 기본 권한 일괄 적용 ----------
    admin.patch(f"/connectors/{access['id']}", json={"enabled": False})
    check(sites not in tools_of(user_a2), "커넥터 중지 → 도구 등록 해제")
    _, r = chat(user_a2, agent["id"], "사이트 목록 알려줘")
    check(any(b["tool"] == sites and "커넥터" in b["reason"] for b in r["blocked_tools"]), "중지된 커넥터 도구는 사유와 함께 제외")
    r = admin.patch(f"/connectors/{access['id']}", json={"enabled": True, "default_departments": ["부서A", "부서B"]}).json()
    check(r["approval_status"] == "approved", "사용/중지·기본 권한 변경은 다시 승인 불필요")
    check(not tools_of(user_b)[sites]["can_use"], "기본값 변경만으로는 기존 도구 권한 유지")
    admin.post(f"/connectors/{access['id']}/apply-defaults")
    check(tools_of(user_b)[sites]["can_use"], "기본 권한 일괄 적용 → 부서B 사용 가능")

    # ---------- 연결 실패 ----------
    r = admin.post("/connectors", json={"name": PREFIX + "nosecret", "display_name": "x", "type": "openapi", "url": ACCESS_SPEC,
                                        "auth_header": "X-API-Token", "secret_env": "NO_SUCH_SECRET_ENV"}).json()
    check(r["status"] == "error" and "NO_SUCH_SECRET_ENV" in r["status_message"] and r["secret_configured"] is False,
          "비밀값 환경변수 없음 → 등록 요청은 되고 상태 error")
    r = admin.post("/connectors", json={"name": PREFIX + "down", "display_name": "x", "type": "mcp",
                                        "url": "http://127.0.0.1:9299/mcp"}).json()
    check(r["status"] == "error" and not r["tools"], f"접속 불가 → 상태 error ({(r['status_message'] or '')[:40]})")
    actions = {l["action"] for l in admin.get("/audit-logs", params={"limit": 300}).json()}
    check({"connector.request", "connector.approve", "connector.reject", "connector.tool_review", "connector.update",
           "connector.apply_defaults", "connector.allowed_hosts", "tool.approval"} <= actions, "커넥터 관리 감사 기록")
finally:
    tamper(False)
    admin.put("/connectors/allowed-hosts", json={"hosts": orig_hosts})
    cleanup(admin)
    check(not [t for t in tools_of(admin) if t.startswith(PREFIX)], "테스트 커넥터 삭제 → 도구 등록 해제")
    check(not [p for p in admin.get("/tool-policies").json() if p["name"].startswith(PREFIX)],
          "커넥터 삭제 → 도구 권한 행도 삭제 (같은 이름으로 다시 등록해도 옛 권한을 물려받지 않음)")
