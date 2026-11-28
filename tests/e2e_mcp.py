r"""MCP 서버 E2E: 에이전트를 MCP 도구로 제공 (OAuth·플랫폼 API 키 인증, 요청자 권한). AUTH_MODE=mock 백엔드를 띄운 상태에서.

    .\.venv\Scripts\python.exe tests\e2e_mcp.py

GPT API 를 쓸 수 없으면 MOCK LLM 으로 백엔드를 띄워도 된다:
    .\.venv\Scripts\python.exe mock_systems\mock_llm.py
    $env:GPT_BASE_URL = "http://127.0.0.1:9204/v1"; $env:GPT_API = "mock"; .\run_backend.ps1
MCP_PUBLIC_URL 은 기본값(http://127.0.0.1:8000) 이어야 한다 (mock 로그인은 로컬 주소에서만 열림).
"""
import asyncio
import base64
import hashlib
import os
import re
import secrets
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlparse

import httpx2
import requests
from mcp import Client as MCPClient
from mcp.client.stdio import StdioServerParameters
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from _common import B, PREFIX, ROOT, Client, check, cleanup, publish_agent, wait_backend

MCP = f"{B}/mcp"
REDIRECT = "http://localhost:9999/callback"


def mcp(token: str, fn):
    """Bearer 토큰으로 MCP 세션을 열고 fn(client) 결과를 돌려준다."""
    async def run():
        http = create_mcp_http_client(headers={"Authorization": f"Bearer {token}"}, timeout=httpx2.Timeout(240))
        async with http:
            async with MCPClient(streamable_http_client(MCP, http_client=http)) as c:
                return await fn(c)
    return asyncio.run(run())


def call(token: str, tool: str, **args):
    return mcp(token, lambda c: c.call_tool(tool, args))


def text(result) -> str:
    return "\n".join(getattr(x, "text", "") for x in result.content)


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    return verifier, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


wait_backend()
admin = Client("admin")
cleanup(admin)
r_a = admin.post("/users", json={"username": PREFIX + "mcp_a", "display_name": "MCP 시험A", "department": "부서A",
                                 "mcp_allowed": True}).json()
r_b = admin.post("/users", json={"username": PREFIX + "mcp_b", "display_name": "MCP 시험B", "department": "부서B",
                                 "mcp_allowed": True}).json()
key_a, key_b = r_a["api_key"], r_b["api_key"]
user_a, user_b = Client(PREFIX + "mcp_a"), Client(PREFIX + "mcp_b")

try:
    calc = Client("user_a").post("/agents", json={
        "name": PREFIX + "MCP 계산", "visibility": "public", "tools": ["calculator"],
        "description": "숫자 계산 전문", "system_prompt": "계산은 반드시 calculator 도구로 한다. 짧게 답한다."}).json()
    hidden = admin.post("/agents", json={"name": PREFIX + "MCP 비공개", "visibility": "private", "tools": []}).json()
    check("id" in calc and "id" in hidden, "테스트 에이전트 (전체 공개 계산 / 관리자 비공개)")
    check(publish_agent(Client("user_a"), calc["id"]).get("mcp_published") is True,
          "MCP 공개: 소유자가 요청 → 다른 관리자가 승인")

    # ---------- 인증 메타데이터 · 401 ----------
    r = requests.post(MCP, json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                      headers={"Accept": "application/json, text/event-stream"}, timeout=10)
    check(r.status_code == 401 and "resource_metadata" in r.headers.get("www-authenticate", ""),
          "토큰 없이 호출 → 401 + WWW-Authenticate(resource_metadata)")
    prm = requests.get(f"{B}/.well-known/oauth-protected-resource/mcp", timeout=10).json()
    check(prm["resource"].rstrip("/") == MCP and prm["authorization_servers"], f"보호 리소스 메타데이터 (RFC 9728): {prm['resource']}")
    asm = requests.get(f"{B}/.well-known/oauth-authorization-server", timeout=10).json()
    check(asm.get("registration_endpoint") and "S256" in asm.get("code_challenge_methods_supported", []),
          "인가 서버 메타데이터: 동적 등록 + PKCE S256")
    bad = requests.post(MCP, json={}, headers={"Authorization": "Bearer mcp_at_wrong", "Accept": "application/json"}, timeout=10)
    check(bad.status_code == 401, "틀린 토큰 → 401")

    # ---------- API 키 Bearer: 도구·권한 ----------
    tools = mcp(key_a, lambda c: c.list_tools()).tools
    by = {t.name: t for t in tools}
    check(set(by) == {"list_agents", "ask_agent", "ask_multi_agent"} and by["list_agents"].annotations.read_only_hint
          and by["ask_agent"].annotations.destructive_hint is False, "도구 3개 + 읽기 전용·파괴 없음 표시")
    listing = text(call(key_a, "list_agents"))
    check(f"agent_id={calc['id']}" in listing and f"agent_id={hidden['id']}" not in listing and "MCP 시험A" in listing,
          "list_agents: 연결한 사용자가 볼 수 있는 에이전트만")
    r = call(key_a, "ask_agent", agent_id=calc["id"], message="12 곱하기 13 은?")
    out = text(r)
    conv_id = int(re.search(r"conversation_id=(\d+)", out).group(1))
    check(not r.is_error and "156" in out and "calculator" in out, f"ask_agent: 에이전트 실행 결과 (conversation_id={conv_id})")
    mine = user_a.get("/conversations", params={"source": "mcp"}).json()
    check(any(c["id"] == conv_id for c in mine) and user_a.get(f"/conversations/{conv_id}/messages").status_code == 200,
          "대화가 연결한 사용자의 대화로 저장 (source=mcp)")
    check(user_b.get(f"/conversations/{conv_id}/messages").status_code == 404, "다른 사용자는 그 대화를 볼 수 없음")
    r = call(key_a, "ask_agent", agent_id=calc["id"], message="7 곱하기 8 은?", conversation_id=conv_id)
    check(not r.is_error and f"conversation_id={conv_id}" in text(r), "conversation_id 로 이어서 묻기")
    r = call(key_b, "ask_agent", agent_id=calc["id"], message="1+1", conversation_id=conv_id)
    check(r.is_error and "찾을 수 없습니다" in text(r), "남의 conversation_id 로 이어가기 → 오류")
    r = call(key_a, "ask_agent", agent_id=hidden["id"], message="안녕")
    check(r.is_error and "찾을 수 없습니다" in text(r), "볼 수 없는 에이전트 → 오류 (존재 여부 숨김)")

    admin.patch("/tool-policies/calculator", json={"requires_approval": True})
    try:
        out = text(call(key_a, "ask_agent", agent_id=calc["id"], message="3 곱하기 3 은?"))
        check("제외된 도구: calculator" in out and "승인" in out, "실행 전 승인이 필요한 도구는 MCP 에서 실행하지 않음")
        listing = text(call(key_a, "list_agents", query="MCP 계산"))
        check("실행 전 승인이 필요해 MCP 에서는 쓰지 않는 도구: calculator" in listing, "list_agents 도 승인 필요 도구를 따로 표시")
    finally:
        admin.patch("/tool-policies/calculator", json={"requires_approval": False})

    r = call(key_a, "ask_multi_agent", message=f"{calc['name']} 에게 9 곱하기 9 를 물어봐줘")
    out = text(r)
    check(not r.is_error and "orchestration_id=" in out and "협업 과정" in out, "ask_multi_agent: 멀티 에이전트 실행")

    # ---------- FastAPI 동작은 그대로 (MCP 경로만 정확히 연결) ----------
    check(requests.delete(f"{B}/health", timeout=10).status_code == 405
          and requests.get(f"{B}/no-such-path", timeout=10).json() == {"detail": "Not Found"},
          "MCP 를 붙여도 FastAPI 의 405·JSON 404 유지")

    # ---------- OAuth (Claude 커넥터 방식): 등록 → 인가 → 로그인 → 토큰 ----------
    def register(redirects):
        return requests.post(f"{B}/register", json={"redirect_uris": redirects, "client_name": PREFIX + "client",
                                                    "token_endpoint_auth_method": "none",
                                                    "grant_types": ["authorization_code", "refresh_token"],
                                                    "response_types": ["code"]}, timeout=10)

    reg = register([REDIRECT])
    client_id = reg.json().get("client_id")
    check(reg.status_code == 201 and client_id, "동적 클라이언트 등록 (RFC 7591, 로컬 주소)")
    check(all(register([u]).status_code == 400 for u in ("https://claude.ai@evil.example.com/api/mcp/auth_callback",
                                                         "http://evil.example.com/cb", "https://evil.example.com/cb")),
          "허용 목록 밖 돌아갈 주소(눈속임 포함)는 등록 거부 → 동의 피싱 방지")
    check(register(["https://claude.ai/api/mcp/auth_callback"]).status_code == 201, "Claude 커넥터 콜백 주소는 등록 허용")

    def authorize(verifier_challenge, resource=MCP, state="st-1"):
        return requests.get(f"{B}/authorize", params={
            "response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT, "code_challenge": verifier_challenge,
            "code_challenge_method": "S256", "state": state, "scope": "agents", "resource": resource},
            allow_redirects=False, timeout=10)

    def login(username: str) -> dict:
        v, c = pkce()
        rid_ = parse_qs(urlparse(authorize(c, state="s").headers["location"]).query)["request"][0]
        loc = requests.post(f"{B}/mcp-auth/login", data={"request": rid_, "decision": "allow", "username": username},
                            allow_redirects=False, timeout=10).headers["location"]
        return requests.post(f"{B}/token", data={"grant_type": "authorization_code", "redirect_uri": REDIRECT,
                                                 "code": parse_qs(urlparse(loc).query)["code"][0], "client_id": client_id,
                                                 "code_verifier": v, "resource": MCP}, timeout=10).json()

    def status(token: str) -> int:
        return requests.post(MCP, json={}, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                             timeout=10).status_code

    verifier, challenge = pkce()
    r = authorize(challenge)
    login_url = r.headers.get("location", "")
    check(r.status_code in (302, 307) and "/mcp-auth/login?request=" in login_url, "인가 요청 → 플랫폼 로그인·동의 화면")
    request_id = parse_qs(urlparse(login_url).query)["request"][0]
    page = requests.get(login_url, timeout=10)
    check(page.status_code == 200 and PREFIX + "client" in page.text and REDIRECT in page.text and "스스로 밝힌 이름" in page.text
          and page.headers.get("x-frame-options") == "DENY", "로그인 화면: 보낼 곳 전체 주소·자칭 이름 표시, 프레임 금지")
    r = requests.post(f"{B}/mcp-auth/login", data={"request": request_id, "decision": "allow", "username": "nobody"},
                      allow_redirects=False, timeout=10)
    check(r.status_code == 401, "없는 사용자로 로그인 → 실패 (요청은 유지)")
    r = requests.post(f"{B}/mcp-auth/login", data={"request": request_id, "decision": "allow", "username": PREFIX + "mcp_a"},
                      allow_redirects=False, timeout=10)
    back = parse_qs(urlparse(r.headers.get("location", "")).query)
    check(r.status_code == 302 and r.headers["location"].startswith(REDIRECT) and back.get("state") == ["st-1"] and back.get("code"),
          "허용 → 인가 코드와 state 를 들고 앱으로 복귀")
    code = back["code"][0]
    token_req = {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "client_id": client_id,
                 "code_verifier": verifier, "resource": MCP}
    wrong = requests.post(f"{B}/token", data={**token_req, "code_verifier": "x" * 50}, timeout=10)
    check(wrong.status_code == 400, "PKCE code_verifier 가 틀리면 토큰 발급 거부")
    tok = requests.post(f"{B}/token", data=token_req, timeout=10).json()
    check(tok.get("access_token", "").startswith("mcp_at_") and tok.get("refresh_token") and tok.get("token_type") == "Bearer",
          "코드 + PKCE → access·refresh 토큰")
    check("MCP 시험A" in text(call(tok["access_token"], "list_agents")), "OAuth 토큰으로 MCP 호출 → 로그인한 사용자 권한")
    check(requests.post(f"{B}/token", data=token_req, timeout=10).status_code == 400 and status(tok["access_token"]) == 401,
          "인가 코드 재사용 → 거부 + 그 코드로 받은 토큰까지 폐기 (RFC 6749 §4.1.2)")
    tok = login(PREFIX + "mcp_a")

    new = requests.post(f"{B}/token", data={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
                                            "client_id": client_id, "resource": MCP}, timeout=10).json()
    check(new.get("access_token") and new["refresh_token"] != tok["refresh_token"], "refresh token 으로 갱신 (교체)")
    old = requests.post(MCP, json={}, headers={"Authorization": f"Bearer {tok['access_token']}", "Accept": "application/json"},
                        timeout=10)
    check(old.status_code == 401 and not text(call(new["access_token"], "list_agents")).startswith("ERROR"),
          "갱신 후 이전 access 는 무효, 새 토큰은 사용 가능")
    def reuse_old():
        return requests.post(f"{B}/token", data={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
                                                 "client_id": client_id}, timeout=10).status_code
    check(reuse_old() == 400 and status(new["access_token"]) != 401,
          "교체 직후 같은 refresh 재시도(응답 유실 등) → 거부만, 새 토큰은 유지")
    time.sleep(11)  # 재시도 유예(REUSE_GRACE 10초)가 지난 뒤
    check(reuse_old() == 400 and status(new["access_token"]) == 401,
          "유예가 지난 뒤 교체된 refresh 가 다시 오면(유출 의심) 그 로그인의 새 토큰까지 모두 폐기")

    verifier2, challenge2 = pkce()
    rid = parse_qs(urlparse(authorize(challenge2, state="st-2").headers["location"]).query)["request"][0]
    r = requests.post(f"{B}/mcp-auth/login", data={"request": rid, "decision": "deny"}, allow_redirects=False, timeout=10)
    check("error=access_denied" in r.headers.get("location", "") and "state=st-2" in r.headers["location"],
          "거부 → access_denied 로 앱에 복귀")
    r = authorize(pkce()[1], resource="http://evil.example.com/mcp")
    check("invalid_target" in r.headers.get("location", "") + r.text, "다른 리소스용 인가 요청 → invalid_target")

    uid, tok2 = r_a["id"], login(PREFIX + "mcp_a")
    admin.patch(f"/users/{uid}", json={"is_active": False})
    locked, api_locked = status(tok2["access_token"]), status(key_a)
    admin.patch(f"/users/{uid}", json={"is_active": True})
    check(locked == 401 and api_locked == 401, "비활성화된 사용자의 토큰·API 키 → 401")
    check(status(tok2["access_token"]) == 401 and status(key_a) != 401,
          "비활성화하면 OAuth 토큰은 폐기 (다시 활성화해도 재로그인 필요), API 키는 다시 사용 가능")
    tok3 = login(PREFIX + "mcp_a")
    new_key = admin.post(f"/users/{uid}/rotate-key").json()["api_key"]
    check(status(tok3["access_token"]) == 401 and status(key_a) == 401 and status(new_key) != 401,
          "API 키 재발급 → 옛 키와 그 사용자의 OAuth 토큰 모두 무효")
    key_a = new_key

    # ---------- MCP 공개 (에이전트별): 승인된 에이전트만 MCP 로 나간다 ----------
    draft = Client("user_a").post("/agents", json={"name": PREFIX + "MCP 공개전", "visibility": "public", "tools": ["calculator"],
                                                   "description": "아직 공개 요청 전"}).json()
    listed = text(call(key_b, "list_agents"))
    r = call(key_b, "ask_agent", agent_id=draft["id"], message="1+1")
    check(draft["name"] not in listed and r.is_error and "찾을 수 없습니다" in text(r),
          "MCP 공개 전: 전체 공개 에이전트라도 MCP 목록에 없고 호출도 거부 (존재 여부 숨김)")
    Client("user_a").post(f"/agents/{draft['id']}/mcp/request")
    check(draft["name"] not in text(call(key_b, "list_agents")), "MCP 공개 요청만으로는 나가지 않음 (승인 대기)")
    check(Client("user_a").post(f"/agents/{draft['id']}/mcp/approve", json={}).status_code == 403,
          "제작자는 MCP 공개를 승인할 수 없음 (관리자만)")
    admin.post(f"/agents/{hidden['id']}/mcp/request")
    check(admin.post(f"/agents/{hidden['id']}/mcp/approve", json={}).status_code == 403
          and Client("admin2").post(f"/agents/{hidden['id']}/mcp/approve", json={}).status_code == 200,
          "관리자도 자기가 요청한 MCP 공개는 승인 불가 → 다른 관리자가 승인")
    check(admin.post(f"/agents/{draft['id']}/mcp/approve", json={}).json().get("mcp_published") is True
          and draft["name"] in text(call(key_b, "list_agents")), "관리자 승인 → MCP 목록에 나옴")
    after = Client("user_a").patch(f"/agents/{draft['id']}", json={"description": "설명만 바꿈"}).json()
    check(after["mcp_published"] is True, "승인 뒤 설명만 바꾸면 MCP 공개 유지")
    after = Client("user_a").patch(f"/agents/{draft['id']}", json={"tools": ["calculator", "get_current_time"]}).json()
    check(after["mcp_status"] == "pending" and draft["name"] not in text(call(key_b, "list_agents")),
          "승인 뒤 도구를 바꾸면 다시 승인 대기 → 그동안 MCP 에서 숨김")
    off = Client("user_a").post(f"/agents/{calc['id']}/mcp/unpublish").json()
    check(off["mcp_status"] == "none" and calc["name"] not in text(call(key_b, "list_agents")), "소유자가 MCP 공개 끄기 → 바로 사라짐")
    publish_agent(Client("user_a"), calc["id"])

    # ---------- MCP 연결 관리: 내 연결 보기 · 개별 끊기 ----------
    tok4 = login(PREFIX + "mcp_a")
    mine = user_a.get("/mcp-connections").json()
    check(len(mine) == 1 and mine[0]["client_name"] and mine[0]["username"] == PREFIX + "mcp_a",
          f"MCP 연결 목록: 내 연결 1건 ({mine[0]['client_name'] if mine else None})")
    everyone = admin.get("/mcp-connections", params={"all": True}).json()
    check(any(c["id"] == mine[0]["id"] for c in everyone) and user_b.get("/mcp-connections", params={"all": True}).json() == [],
          "관리자는 모든 사용자의 연결을 보고, 일반 사용자는 all 을 줘도 자기 것만")
    check(user_b.delete(f"/mcp-connections/{mine[0]['id']}").status_code == 404 and status(tok4["access_token"]) != 401,
          "남의 연결은 끊을 수 없음 (존재 여부 숨김)")
    check(user_a.delete(f"/mcp-connections/{mine[0]['id']}").status_code == 204 and status(tok4["access_token"]) == 401
          and user_a.get("/mcp-connections").json() == [], "내 연결 끊기 → 그 연결의 토큰 즉시 무효")
    tok5 = login(PREFIX + "mcp_a")
    cid = user_a.get("/mcp-connections").json()[0]["id"]
    check(admin.delete(f"/mcp-connections/{cid}").status_code == 204 and status(tok5["access_token"]) == 401,
          "관리자가 사용자의 연결을 강제로 끊기")

    # ---------- MCP 사용 허용 (사용자별): 꺼지면 연결·호출 모두 거부 ----------
    tok6 = login(PREFIX + "mcp_a")
    admin.patch(f"/users/{uid}", json={"mcp_allowed": False})
    check(status(tok6["access_token"]) == 401 and status(key_a) == 401, "MCP 사용 허용을 끄면 OAuth 토큰·API 키 모두 MCP 에서 거부")
    check(user_a.get("/me").status_code == 200, "MCP 사용 허용을 꺼도 플랫폼 API 는 그대로 쓸 수 있음")
    rid = parse_qs(urlparse(authorize(pkce()[1], state="st-3").headers["location"]).query)["request"][0]
    r = requests.post(f"{B}/mcp-auth/login", data={"request": rid, "decision": "allow", "username": PREFIX + "mcp_a"},
                      allow_redirects=False, timeout=10)
    check(r.status_code == 403 and "MCP 사용이 허용되지 않은" in r.text, "MCP 사용이 꺼진 사용자는 커넥터 로그인도 거부")
    admin.patch(f"/users/{uid}", json={"mcp_allowed": True})
    check(status(key_a) != 401 and status(tok6["access_token"]) == 401,
          "다시 켜면 API 키는 쓸 수 있고, 끊긴 OAuth 연결은 다시 로그인해야 함")

    # ---------- 감사 · 호출 수 제한 ----------
    actions = {(l["action"], l["outcome"]) for l in admin.get("/audit-logs", params={"limit": 300}).json()}
    check({("mcp.call", "success"), ("mcp.call", "denied"), ("oauth.register", "success"), ("oauth.authorize", "success"),
           ("oauth.authorize", "denied"), ("oauth.token", "success")} <= actions, "감사 로그: MCP 호출·OAuth 등록·인가·토큰")
    check({("agent.mcp_request", "success"), ("agent.mcp_approve", "success"), ("agent.mcp_approve", "denied"),
           ("agent.mcp_unpublish", "success"), ("mcp.disconnect", "success")} <= actions,
          "감사 로그: MCP 공개 요청·승인·거부·끄기, 연결 끊기")

    # ---------- stdio (Claude Desktop 로컬 설정 방식): 백엔드와 같은 DB 를 쓰는 별도 프로세스 ----------
    env = {**os.environ, "AGENT_PLATFORM_API_KEY": key_b, "PYTHONIOENCODING": "utf-8"}
    stdio = StdioServerParameters(command=sys.executable, args=["-m", "app.mcp_server", "--stdio"],
                                  cwd=str(ROOT / "backend"), env=env)

    async def via_stdio():
        async with MCPClient(stdio) as c:
            return [t.name for t in (await c.list_tools()).tools], text(await c.call_tool("list_agents", {}))
    names, listing = asyncio.run(via_stdio())
    check(len(names) == 3 and "MCP 시험B" in listing and f"agent_id={hidden['id']}" not in listing,
          "stdio 모드: API 키 사용자로 같은 도구·같은 권한")
    bad_env = {**env, "AGENT_PLATFORM_API_KEY": "ap_wrong"}
    proc = subprocess.run([sys.executable, "-m", "app.mcp_server", "--stdio"], cwd=str(ROOT / "backend"), env=bad_env,
                          capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    check(proc.returncode == 2, "stdio 모드: 틀린 API 키 → 시작하지 않음")

    async def burst(c):
        results = [await c.call_tool("list_agents", {}) for _ in range(25)]
        return [r.is_error for r in results]
    errors = mcp(key_b, burst)
    check(not errors[0] and errors[-1], f"사용자별 분당 호출 수 제한 (25회 중 {sum(errors)}회 거부)")
finally:
    admin.patch("/tool-policies/calculator", json={"requires_approval": False})
    for who in (user_a, user_b):
        for o in who.get("/orchestrations").json():
            who.delete(f"/orchestrations/{o['id']}")
    cleanup(admin)
