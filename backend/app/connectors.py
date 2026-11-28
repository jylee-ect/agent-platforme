"""커넥터: 외부 시스템의 기능을 찾아(동기화) 플랫폼 도구로 등록하고, 호출을 대신 수행한다.

지원 유형
  mcp     : MCP 서버 (Streamable HTTP). tools/list 로 도구를 찾고 tools/call 로 호출
  openapi : REST API. OpenAPI(JSON) 명세의 operation 하나를 도구 하나로 만든다.
            기본은 GET 만 가져오고, allow_write=True 일 때만 POST·PUT·PATCH·DELETE 도 가져온다 (위험 high, 관리자만)

등록된 도구 이름은 '<커넥터 이름>__<원래 이름>' 이고, 권한·감사는 내장 도구와 똑같이 적용된다.
비밀값은 DB 에 두지 않고 secret_env(환경변수 이름)로 참조한다.

등록 통제 (A6)
  - 허용 주소 목록: 관리자가 정한 호스트(설정 connector_allowed_hosts)로만 연결·호출한다. 명세가 가리키는 호출 주소도 확인
  - 등록 승인: 제작자·관리자가 요청(pending) → 요청자가 아닌 관리자가 승인해야 도구로 등록 (approval_status)
  - 도구 설명 검토: 설명·입력 형식이 처음 보이거나 바뀐 도구는 관리자가 검토하기 전까지 등록하지 않는다 (tool_reviews)
    도구 설명은 모델에게 그대로 전달되므로, 설명에 숨긴 지시문(도구 오염)이 검토 없이 들어오지 않게 한다

데이터 접근 권한은 하위 시스템(데이터 플랫폼)이 판단한다. identity_secret_env 를 지정하면 요청자 신원을
서명 토큰(identity.py)으로 보내고, 하위 시스템의 거부(401·403)는 감사 로그에 denied 로 남긴다.
"""
import asyncio
import hashlib
import json
import logging
import os
import re
import time
from urllib.parse import quote, urljoin, urlparse

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import audit, identity
from .context import ToolContext, tool_context
from .config import CONNECTOR_ALLOWED_HOSTS
from .db import Agent, Connector, ToolPolicy, User, UserToolOverride, utcnow
from .governance_store import ensure_tool_policies, get_setting
from .tools import REGISTRY, Tool

log = logging.getLogger("agent_platform.connectors")

NAME_PATTERN = r"^[a-z][a-z0-9_]{1,29}$"
MAX_RESULT_CHARS = 8000
TIMEOUT_SECONDS = 20
WRITE_METHODS = ("post", "put", "patch", "delete")


def platform_tool_name(connector_name: str, original: str) -> str:
    # OpenAI 함수 이름 규칙: 영문·숫자·_- 만, 최대 64자
    return f"{connector_name}__{re.sub(r'[^A-Za-z0-9_-]', '_', original)}"[:64]


# ---------- 허용 주소 · 승인 · 도구 검토 ----------

def allowed_hosts(session: Session) -> list[str]:
    """관리자가 정한 허용 호스트 (없으면 환경변수 CONNECTOR_ALLOWED_HOSTS). '*.example.com' 은 하위 도메인 전체."""
    value = get_setting(session, "connector_allowed_hosts")
    if value is None:
        value = [h.strip() for h in CONNECTOR_ALLOWED_HOSTS.split(",") if h.strip()]
    return list(value)


def host_allowed(url: str | None, allowed: list[str]) -> bool:
    host = (urlparse(url or "").hostname or "").lower()
    for pattern in (p.strip().lower() for p in allowed):
        if host and (host == pattern or (pattern.startswith("*.") and host.endswith(pattern[1:]))):
            return True
    return False


def check_hosts(session: Session, *urls: str | None) -> None:
    allowed = allowed_hosts(session)
    bad = [u for u in urls if u and not host_allowed(u, allowed)]
    if bad:
        raise ValueError(f"허용 주소 목록에 없는 호스트입니다: {', '.join(urlparse(u).hostname or u for u in bad)} "
                         f"(허용: {', '.join(allowed) or '없음'})")


def is_approved(c: Connector) -> bool:
    return c.approval_status in (None, "approved")  # NULL = 승인 절차 도입 전 등록


def tool_hash(t: dict) -> str:
    """도구 설명·입력 형식 지문. 바뀌면 다시 검토한다."""
    raw = json.dumps({"description": t.get("description", ""), "schema": t.get("input_schema")}, sort_keys=True,
                     ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def review_status(c: Connector, t: dict) -> str:
    """approved | pending | rejected. 지문이 기록과 다르면(설명이 바뀜) pending."""
    if c.tool_reviews is None:
        # 검토 기록 도입 전 승인된 커넥터는 지금 도구를 승인으로 본다 (다음 동기화 때 기준으로 기록)
        return "approved" if c.approval_status is None else "pending"
    r = c.tool_reviews.get(t["name"])
    if not r or r.get("hash") != tool_hash(t):
        return "pending"
    return r.get("status", "pending")


def mark_reviews(c: Connector, names: list[str], status: str, by: str) -> None:
    tools = {t["name"]: t for t in (c.tools_cache or {}).get("tools", [])}
    reviews = dict(c.tool_reviews or {})
    for name in names:
        if name in tools:
            reviews[name] = {"hash": tool_hash(tools[name]), "status": status, "by": by}
    c.tool_reviews = reviews  # 새 dict 를 대입해야 JSON 컬럼 변경이 저장된다


def _env_secret(name: str, what: str) -> str:
    secret = os.getenv(name)
    if not secret:
        raise ValueError(f"{what} 환경변수 {name} 가 서버에 설정되어 있지 않습니다")
    return secret


def build_headers(c: Connector | dict, user: User | None, ctx: ToolContext | None = None) -> dict[str, str]:
    g = c.get if isinstance(c, dict) else lambda k: getattr(c, k)
    headers: dict[str, str] = {}
    if g("auth_header") and g("secret_env"):
        headers[g("auth_header")] = (g("auth_prefix") or "") + _env_secret(g("secret_env"), "비밀값")
    if g("forward_user") and user is not None:
        # 하위 시스템이 요청자를 알고 자체 권한·감사를 적용할 수 있게 전달 (HTTP 헤더는 ASCII 만 가능 → 부서는 URL 인코딩)
        headers["X-Forwarded-User"] = user.username
        headers["X-Forwarded-Department"] = quote(user.department or "")
    if g("identity_secret_env") and user is not None:
        # 위조할 수 없는 요청자 신원. 하위 시스템은 이 토큰만 권한 판단 근거로 쓴다
        claims = {"sub": user.username, "name": user.display_name, "dept": user.department, "role": user.role,
                  "aud": g("name"), "agent_id": ctx.agent_id if ctx else None,
                  "conversation_id": ctx.conversation_id if ctx else None}
        headers[identity.HEADER_NAME] = identity.sign(claims, _env_secret(g("identity_secret_env"), "신원 서명 비밀값"))
    return headers


# ---------- MCP ----------

async def _mcp(url: str, headers: dict, action, *args):
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

    http_client = create_mcp_http_client(headers=headers, timeout=httpx2.Timeout(TIMEOUT_SECONDS))
    async with http_client:
        async with Client(streamable_http_client(url, http_client=http_client)) as client:
            return await action(client, *args)


async def _mcp_list(client):
    return (await client.list_tools()).tools


async def _mcp_call(client, name: str, arguments: dict):
    return await client.call_tool(name, arguments)


def discover_mcp(c: Connector) -> list[dict]:
    tools = asyncio.run(_mcp(c.url, build_headers(c, None), _mcp_list))
    result = []
    for t in tools:
        ann = t.annotations
        read_only = bool(ann and ann.read_only_hint) and not (ann and ann.destructive_hint)
        result.append({"name": t.name, "description": t.description or "", "input_schema": t.input_schema,
                       "read_only": read_only})
    return result


def call_mcp(c: dict, tool: dict, arguments: dict, user: User | None, ctx: ToolContext | None) -> tuple[str, int | None]:
    r = asyncio.run(_mcp(c["url"], build_headers(c, user, ctx), _mcp_call, tool["name"], arguments))
    if r.structured_content is not None:
        text = json.dumps(r.structured_content, ensure_ascii=False)
    else:
        text = "\n".join(getattr(x, "text", "") for x in r.content)
    return ("ERROR: " if r.is_error else "") + text, None


# ---------- OpenAPI ----------

def _resolve(spec: dict, node, depth: int = 0):
    """명세 내부 $ref 를 펼친다 (순환 참조는 깊이 제한으로 끊음)."""
    if depth > 8:
        return {}
    if isinstance(node, dict):
        if "$ref" in node and isinstance(node["$ref"], str) and node["$ref"].startswith("#/"):
            target = spec
            for part in node["$ref"][2:].split("/"):
                target = target.get(part, {})
            return _resolve(spec, target, depth + 1)
        return {k: _resolve(spec, v, depth + 1) for k, v in node.items()}
    if isinstance(node, list):
        return [_resolve(spec, v, depth + 1) for v in node]
    return node


def parse_openapi(spec: dict, allow_write: bool) -> list[dict]:
    tools = []
    for path, item in (spec.get("paths") or {}).items():
        common = item.get("parameters", [])
        for method in ("get", *WRITE_METHODS):
            op = item.get(method)
            if not op or (method in WRITE_METHODS and not allow_write):
                continue
            props, required, locations = {}, [], {}
            for p in _resolve(spec, common + op.get("parameters", [])):
                if p.get("in") not in ("path", "query"):
                    continue
                schema = dict(p.get("schema") or {"type": "string"})
                if p.get("description"):
                    schema["description"] = p["description"]
                props[p["name"]] = schema
                locations[p["name"]] = p["in"]
                if p.get("required") or p["in"] == "path":
                    required.append(p["name"])
            body = (_resolve(spec, op.get("requestBody") or {}).get("content") or {}).get("application/json")
            if body:
                props["body"] = body.get("schema") or {"type": "object"}
                if op["requestBody"].get("required"):
                    required.append("body")
            name = op.get("operationId") or f"{method}_{path}"
            description = " ".join(x for x in (op.get("summary"), op.get("description")) if x) or f"{method.upper()} {path}"
            tools.append({"name": name, "description": description, "method": method.upper(), "path": path,
                          "read_only": method == "get", "locations": locations,
                          "input_schema": {"type": "object", "properties": props, "required": required}})
    return tools


def _openapi_base(c: Connector, spec: dict) -> str:
    if c.base_url:
        return c.base_url
    servers = spec.get("servers") or []
    if servers and servers[0].get("url"):
        return urljoin(c.url, servers[0]["url"])  # 상대 경로면 명세 주소 기준
    u = urlparse(c.url)
    return f"{u.scheme}://{u.netloc}"


def discover_openapi(c: Connector) -> tuple[list[dict], str]:
    resp = httpx.get(c.url, headers=build_headers(c, None), timeout=TIMEOUT_SECONDS)
    resp.raise_for_status()
    spec = resp.json()
    if "paths" not in spec:
        raise ValueError("OpenAPI 명세가 아닙니다 (paths 없음)")
    return parse_openapi(spec, c.allow_write), _openapi_base(c, spec)


def call_openapi(c: dict, tool: dict, arguments: dict, user: User | None, ctx: ToolContext | None) -> tuple[str, int]:
    path = tool["path"]
    query = {}
    for key, value in arguments.items():
        where = tool["locations"].get(key)
        if where == "path":
            path = path.replace("{" + key + "}", quote(str(value), safe=""))
        elif where == "query" and value is not None:
            query[key] = value
    url = c["resolved_base_url"].rstrip("/") + path
    resp = httpx.request(tool["method"], url, params=query, json=arguments.get("body"),
                         headers=build_headers(c, user, ctx), timeout=TIMEOUT_SECONDS)
    prefix = "" if resp.is_success else "ERROR: "
    return f"{prefix}HTTP {resp.status_code}\n{resp.text}", resp.status_code


# ---------- 동기화 · 등록 ----------

def _snapshot(c: Connector) -> dict:
    """도구 함수가 들고 있을 커넥터 설정 사본 (호출 시점에 DB 를 다시 읽지 않기 위함)."""
    return {k: getattr(c, k) for k in ("id", "name", "display_name", "type", "url", "auth_header", "auth_prefix",
                                       "secret_env", "forward_user", "identity_secret_env")} | {
        "resolved_base_url": (c.tools_cache or {}).get("base_url") if isinstance(c.tools_cache, dict) else None}


def _make_func(snapshot: dict, tool: dict):
    def call(**arguments):
        ctx = tool_context.get()
        user = ctx.user if ctx else None
        started = time.monotonic()
        status = None
        target = snapshot["url"] if snapshot["type"] == "mcp" else snapshot["resolved_base_url"]
        if ctx and not host_allowed(target, allowed_hosts(ctx.session)):
            # 등록 뒤 허용 목록에서 빠진 주소는 바로 호출을 멈춘다
            result, outcome = "ERROR: 관리자가 허용한 주소 목록에 없는 시스템이라 호출하지 않았습니다", "blocked"
        else:
            try:
                fn = call_mcp if snapshot["type"] == "mcp" else call_openapi
                result, status = fn(snapshot, tool, arguments, user, ctx)
                # 401·403 = 하위 시스템이 이 요청자의 데이터 접근을 거부함 (플랫폼 오류가 아님)
                outcome = "denied" if status in (401, 403) else "error" if result.startswith("ERROR") else "success"
            except Exception as e:
                result, outcome = f"ERROR: {snapshot['display_name']} 호출 실패: {type(e).__name__}: {str(e)[:300]}", "error"
        if outcome == "denied":
            result += "\n(데이터 플랫폼이 이 사용자의 접근을 거부했습니다. 우회하지 말고 사용자에게 사유를 그대로 안내하세요.)"
        if ctx:
            # 인자 값은 남기지 않는다 (개인정보·업무 데이터가 들어갈 수 있음)
            audit.record(ctx.session, user, "connector.call", target_type="connector", target_id=snapshot["name"],
                         outcome="denied" if outcome == "blocked" else outcome, commit=False,
                         detail={"tool": tool["name"], "argument_keys": sorted(arguments), "http_status": status,
                                 "elapsed_ms": int((time.monotonic() - started) * 1000), "agent_id": ctx.agent_id})
        return result[:MAX_RESULT_CHARS]

    return call


def unregister(connector_name: str) -> None:
    for name in [n for n, t in list(REGISTRY.items()) if t.source == connector_name]:
        REGISTRY.pop(name, None)


def purge_policies(session: Session, connector_name: str) -> None:
    """커넥터 삭제 시 그 도구의 권한 행도 지운다. 남겨 두면 같은 이름으로 다시 등록할 때 옛 권한을 물려받는다."""
    prefix = f"{connector_name}__"
    session.execute(delete(ToolPolicy).where(ToolPolicy.tool_name.startswith(prefix, autoescape=True)))
    session.execute(delete(UserToolOverride).where(UserToolOverride.tool_name.startswith(prefix, autoescape=True)))


def register(c: Connector) -> list[str]:
    """동기화 결과(tools_cache)로 도구를 등록한다. 중지·미승인 커넥터와 검토 전 도구는 등록하지 않는다."""
    unregister(c.name)
    if not c.enabled or not is_approved(c) or not isinstance(c.tools_cache, dict):
        return []
    snapshot = _snapshot(c)
    names = []
    for t in c.tools_cache.get("tools", []):
        if review_status(c, t) != "approved":
            continue
        name = platform_tool_name(c.name, t["name"])
        write = not t.get("read_only", True)
        REGISTRY[name] = Tool(
            name=name, description=f"[{c.display_name}] {t['description']}"[:1000],
            parameters=t["input_schema"] or {"type": "object", "properties": {}}, func=_make_func(snapshot, t),
            # 데이터를 바꾸는 기능은 위험 high + 기본 관리자만 (관리자가 도구 권한에서 바꿀 수 있음)
            risk="high" if write else c.default_risk,
            roles=("admin",) if write else (tuple(c.default_roles) if c.default_roles else None),
            departments=tuple(c.default_departments) if c.default_departments else None,
            source=c.name, writes=write,  # 데이터를 바꾸는 기능은 기본으로 실행 전 사람 승인
        )
        names.append(name)
    return names


def sync(session: Session, c: Connector) -> None:
    """외부 시스템에서 기능 목록을 다시 읽어 등록한다. 실패해도 예외를 던지지 않고 상태에 기록한다."""
    if c.tool_reviews is None and c.approval_status is None and isinstance(c.tools_cache, dict):
        # 검토 기록 도입 전 커넥터: 지금 도구를 기준으로 기록 → 이후 새로 생기거나 바뀐 도구만 검토 대상
        mark_reviews(c, [t["name"] for t in c.tools_cache.get("tools", [])], "approved", "system")
    try:
        check_hosts(session, c.url, c.base_url)
        if c.type == "mcp":
            tools, base = discover_mcp(c), None
        else:
            tools, base = discover_openapi(c)
            check_hosts(session, base)  # 명세가 다른 주소를 호출 주소로 지정할 수 있다
        c.tools_cache = {"tools": tools, "base_url": base}
        pending = sum(review_status(c, t) == "pending" for t in tools) if is_approved(c) else 0
        c.status, c.status_message = "ok", f"도구 {len(tools)}개" + (f" (검토 대기 {pending}개)" if pending else "")
    except Exception as e:
        cause = e.exceptions[0] if isinstance(e, BaseExceptionGroup) and e.exceptions else e
        c.status, c.status_message = "error", f"{type(cause).__name__}: {str(cause)[:300]}"
        log.warning("커넥터 %s 동기화 실패: %s", c.name, c.status_message)
    c.last_synced_at = utcnow()
    register(c)
    ensure_tool_policies(session)  # 새로 찾은 도구의 권한 행을 커넥터 기본값으로 만든다


def load_all(session: Session) -> None:
    """서버 시작 시: 마지막 동기화 결과로 도구를 등록한다 (네트워크 호출 없음)."""
    names = set()
    for c in session.scalars(select(Connector)):
        register(c)
        names.add(c.name)
    # 이미 삭제된 커넥터의 권한 행 정리 (purge_policies 도입 전에 지운 커넥터)
    for tool_name in session.scalars(select(ToolPolicy.tool_name).where(ToolPolicy.tool_name.contains("__"))):
        if tool_name.split("__", 1)[0] not in names and tool_name not in REGISTRY:
            purge_policies(session, tool_name.split("__", 1)[0])
    # 코드에서 없어진 내장 도구의 권한 행 정리 (예: 데이터 플랫폼으로 옮긴 표준 문서 도구)
    gone = [n for n in session.scalars(select(ToolPolicy.tool_name)) if "__" not in n and n not in REGISTRY]
    if gone:
        session.execute(delete(ToolPolicy).where(ToolPolicy.tool_name.in_(gone)))
        session.execute(delete(UserToolOverride).where(UserToolOverride.tool_name.in_(gone)))
    # 에이전트에서도 없어진 내장 도구를 뺀다 (커넥터 도구는 커넥터가 잠시 중지됐을 수 있어 그대로 둔다)
    for agent in session.scalars(select(Agent)):
        kept = [n for n in agent.tools if "__" in n or n in REGISTRY]
        if kept != agent.tools:
            agent.tools = kept
    ensure_tool_policies(session)
    session.commit()
