r"""포털용 API E2E: 웹 로그인 세션(쿠키) · 같은 출처 검사 · 세션 폐기 · 플레이그라운드. AUTH_MODE=mock 백엔드를 띄운 상태에서.

    .\.venv\Scripts\python.exe tests\e2e_portal.py

화면(브라우저) 테스트는 tests\web_e2e.py, MCP 공개·연결 관리·MCP 사용 허용은 tests\e2e_mcp.py 에 있다.
플레이그라운드 대화형(실제 GPT 호출)은 web_e2e.py 에서 본다.
"""
import requests

from _common import B, PREFIX, Client, check, cleanup, publish_agent, wait_backend

SAME = {"Origin": B}  # 브라우저가 같은 출처에서 보낸 요청처럼


def browser(username: str | None = None) -> requests.Session:
    s = requests.Session()
    if username:
        r = s.post(f"{B}/auth/login", json={"username": username}, headers=SAME, timeout=10)
        assert r.status_code == 200, r.text
    return s


wait_backend()
admin = Client("admin")
cleanup(admin)

try:
    # ---------- 로그인 · 세션 쿠키 ----------
    personas = requests.get(f"{B}/auth/personas", timeout=10).json()
    by_name = {p["username"]: p for p in personas}
    check({"admin", "admin2", "user_a", "user_d"} <= set(by_name) and by_name["user_d"]["mcp_allowed"] is False
          and by_name["user_a"]["mcp_allowed"] is True, "로그인 화면용 사용자 목록: 역할과 MCP 허용 여부 포함")
    s = requests.Session()
    r = s.post(f"{B}/auth/login", json={"username": "user_a"}, headers=SAME, timeout=10)
    cookie = r.headers.get("set-cookie", "")
    check(r.status_code == 200 and r.json()["username"] == "user_a" and "HttpOnly" in cookie and "SameSite=strict" in cookie
          and "ap_session=" in cookie, "로그인 → 세션 쿠키 (HttpOnly, SameSite=Strict)")
    check(s.get(f"{B}/me", timeout=10).json()["username"] == "user_a" and requests.get(f"{B}/me", timeout=10).status_code == 401,
          "쿠키로 사용자 식별, 쿠키가 없으면 401")
    check(requests.post(f"{B}/auth/login", json={"username": PREFIX + "없는사람"}, headers=SAME, timeout=10).status_code == 401
          and requests.post(f"{B}/auth/login", json={}, headers=SAME, timeout=10).status_code == 400,
          "없는 사용자 → 401, 값 없이 로그인 → 400")
    check(requests.post(f"{B}/auth/login", data={"username": "admin"}, headers=SAME, timeout=10).status_code == 422,
          "로그인은 JSON 본문만 받음 (HTML 폼 전송 거부)")

    # ---------- 같은 출처 검사 (다른 사이트가 내 쿠키로 몰래 보내는 요청 차단) ----------
    body = {"agent_id": 1}
    codes = [s.post(f"{B}/conversations", json=body, headers=h, timeout=10).status_code for h in (
        {"Origin": "http://evil.example"},                       # 다른 사이트
        {"Origin": "http://127.0.0.1:8501"},                     # 같은 PC 의 다른 포트 (SameSite 로는 못 막는 경우)
        {"Origin": B, "Sec-Fetch-Site": "cross-site"},           # 브라우저가 교차 사이트라고 표시
        {"Origin": B, "Sec-Fetch-Site": "same-site"},            # 같은 사이트지만 다른 출처
        {},                                                      # 출처 정보가 전혀 없음
    )]
    check(codes == [403] * 5, f"쿠키로 인증된 변경 요청: 같은 출처가 아니면 403 {codes}")
    ok = s.post(f"{B}/conversations", json=body, headers={"Origin": B, "Sec-Fetch-Site": "same-origin"}, timeout=10)
    check(ok.status_code == 201 and s.delete(f"{B}/conversations/{ok.json()['id']}", headers=SAME, timeout=10).status_code == 204,
          "같은 출처에서 온 변경 요청은 통과")
    check(s.get(f"{B}/agents", headers={"Origin": "http://evil.example"}, timeout=10).status_code == 200,
          "조회(GET)는 출처 검사 대상이 아님")
    check(requests.post(f"{B}/auth/login", json={"username": "admin"}, headers={"Origin": "http://evil.example"}, timeout=10).status_code == 403
          and requests.post(f"{B}/auth/login", json={"username": "admin"}, timeout=10).status_code == 403,
          "로그인 요청도 같은 출처에서 온 것만 받음")
    check(Client("user_a").post("/conversations", json=body).status_code == 201, "헤더 인증(X-User) 요청은 출처 검사 없이 그대로 동작")
    denied = [l for l in admin.get("/audit-logs", params={"limit": 50, "action": "auth.failed"}).json()
              if (l.get("detail") or {}).get("reason") == "cross_origin"]
    check(len(denied) >= 5, "다른 출처 요청 거부가 감사 로그에 남음")

    # ---------- 로그아웃 · 세션 폐기 ----------
    check(s.post(f"{B}/auth/logout", headers=SAME, timeout=10).status_code == 204 and s.get(f"{B}/me", timeout=10).status_code == 401,
          "로그아웃 → 세션 삭제")
    made = admin.post("/users", json={"username": PREFIX + "portal", "display_name": "포털 시험", "department": "부서A"}).json()
    check(made["mcp_allowed"] is False, "새 사용자의 MCP 사용 허용은 기본 꺼짐")
    uid, key = made["id"], made["api_key"]
    k = requests.Session()
    r = k.post(f"{B}/auth/login", json={"api_key": key}, headers=SAME, timeout=10)
    check(r.status_code == 200 and k.get(f"{B}/me", timeout=10).json()["username"] == PREFIX + "portal", "API 키로 웹 로그인 (세션 쿠키 발급)")
    check(key not in r.headers.get("set-cookie", "") and key not in r.text, "응답과 쿠키에 API 키가 실리지 않음")
    admin.post(f"/users/{uid}/rotate-key")
    check(k.get(f"{B}/me", timeout=10).status_code == 401, "API 키 재발급 → 그 사용자의 웹 세션도 무효")
    new_key = admin.post(f"/users/{uid}/rotate-key").json()["api_key"]
    k.post(f"{B}/auth/login", json={"api_key": new_key}, headers=SAME, timeout=10)
    admin.patch(f"/users/{uid}", json={"is_active": False})
    check(k.get(f"{B}/me", timeout=10).status_code == 401, "사용자 비활성화 → 웹 세션 무효")
    admin.patch(f"/users/{uid}", json={"is_active": True})
    check(k.get(f"{B}/me", timeout=10).status_code == 401, "다시 활성화해도 이전 세션은 살아나지 않음")
    actions = {l["action"] for l in admin.get("/audit-logs", params={"limit": 200}).json()}
    check({"auth.login", "auth.logout"} <= actions, "감사 로그: 로그인·로그아웃")

    # ---------- 플레이그라운드 (실제 MCP 경로) ----------
    a = browser("user_a")
    tools = a.get(f"{B}/playground/tools", timeout=60)
    check(tools.status_code == 200 and [t["name"] for t in tools.json()] == ["list_agents", "ask_agent", "ask_multi_agent"],
          "플레이그라운드: MCP 도구 목록 (실제 MCP 호출)")
    mine = Client("user_a").post("/agents", json={"name": PREFIX + "포털 미공개", "visibility": "private", "tools": ["calculator"],
                                                 "system_prompt": "계산은 반드시 calculator 도구로 한다. 짧게 답한다."}).json()
    listed = a.post(f"{B}/playground/call", json={"tool": "list_agents", "arguments": {}}, headers=SAME, timeout=60).json()
    check(not listed["is_error"] and mine["name"] in listed["text"] and "MCP 공개 전" in listed["text"],
          "플레이그라운드: 승인 전인 내 에이전트도 보임 ('MCP 공개 전' 표시)")
    other = browser("user_a2").post(f"{B}/playground/call", json={"tool": "list_agents", "arguments": {}}, headers=SAME, timeout=60).json()
    check(mine["name"] not in other["text"], "플레이그라운드: 남의 미공개 에이전트는 보이지 않음")
    r = a.post(f"{B}/playground/call", json={"tool": "ask_agent", "arguments": {"agent_id": mine["id"], "message": "12 곱하기 12"}},
               headers=SAME, timeout=300).json()
    check(not r["is_error"] and "144" in r["text"], "플레이그라운드: 내 미공개 에이전트를 MCP 로 시험 호출")
    check(len(r["traces"]) == 1 and r["traces"][0]["source"] == "mcp" and any(e.get("tool") == "calculator" for e in r["traces"][0]["events"]),
          "플레이그라운드: 에이전트가 안에서 한 일(실행 기록)을 함께 돌려줌")
    r = a.post(f"{B}/playground/call", json={"tool": "list_agents", "arguments": {"query": "이런 긴 문장으로 검색하면 맞는 에이전트가 없을 것"}},
               headers=SAME, timeout=60).json()
    check("전체를 보여 줍니다" in r["text"] and mine["name"] in r["text"], "에이전트 목록: 검색어가 안 맞으면 숨기지 않고 전체를 보여 줌")
    d = browser("user_d")
    check(d.get(f"{B}/playground/tools", timeout=30).status_code == 403
          and d.post(f"{B}/playground/call", json={"tool": "list_agents", "arguments": {}}, headers=SAME, timeout=30).status_code == 403,
          "MCP 사용이 꺼진 사용자는 플레이그라운드도 쓸 수 없음")
    check(a.get(f"{B}/mcp-connections", timeout=10).json() == [], "플레이그라운드 호출은 MCP 연결로 세지 않음")
    publish_agent(Client("user_a"), mine["id"])
    listed = a.post(f"{B}/playground/call", json={"tool": "list_agents", "arguments": {}}, headers=SAME, timeout=60).json()
    check(mine["name"] in listed["text"] and "MCP 공개 전" not in listed["text"].split(mine["name"])[1].split("\n")[0],
          "승인 뒤에는 '공개 전' 표시가 사라짐")
finally:
    cleanup(admin)
print("\n포털 API E2E 통과")
