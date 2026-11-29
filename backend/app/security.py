"""인증과 초기 데이터.

사용자 식별 (SSO 도입 시 get_current_user 만 교체):
  - X-API-Key : 외부 시스템 연동용 키 (모든 모드)
  - X-User    : 아이디만으로 식별 (AUTH_MODE=mock 일 때만. 비밀값이 없으므로 테스트 전용)
  - 세션 쿠키 : 웹 화면(포털). POST /auth/login 으로 받는다. 변경 요청은 같은 출처에서 온 것만 받는다
"""
import hashlib
import logging
import secrets
import time
from urllib.parse import urlparse

from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import APIKeyHeader
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import audit
from .config import (ADMIN_API_KEY, AUTH_MODE, DEFAULT_MODEL, DEFAULT_REASONING_EFFORT, INITIAL_ADMIN_KEY_FILE,
                     PORTAL_ORIGINS, SESSION_TTL_HOURS)
from .db import Agent, Conversation, User, WebSession, get_session, utcnow
from .governance_store import default_token_limit, ensure_tool_policies, get_setting, set_setting
from .policy import mcp_fingerprint

log = logging.getLogger("agent_platform")

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="외부 연동용 API 키")
user_header = APIKeyHeader(name="X-User", auto_error=False, description="(mock 모드) 사용자 아이디. 예: admin, security, user_a")

# 거버넌스 테스트용 페르소나 (AUTH_MODE=mock 일 때 자동 생성)
PERSONAS = [
    {"username": "admin", "display_name": "관리자", "role": "admin", "department": "플랫폼팀", "clearance": "confidential"},
    # 커넥터 등록 2인 승인 시험용 두 번째 관리자 (요청한 관리자는 자기 요청을 승인할 수 없음)
    {"username": "admin2", "display_name": "관리자2 (승인 담당)", "role": "admin", "department": "플랫폼팀", "clearance": "confidential"},
    # 보안 담당자: 모든 에이전트·커넥터·도구·관리 화면을 조회·사용한다 (변경·승인은 관리자). 데이터 전체 열람은 데이터 플랫폼이 준다
    {"username": "security", "display_name": "보안 담당자", "role": "security", "department": "정보보호팀", "clearance": "confidential"},
    {"username": "user_a", "display_name": "사용자 (부서A 제작자)", "role": "builder", "department": "부서A", "clearance": "internal"},
    {"username": "user_a2", "display_name": "같은 부서 사용자", "role": "user", "department": "부서A", "clearance": "internal"},
    {"username": "user_b", "display_name": "다른 부서 사용자", "role": "user", "department": "부서B", "clearance": "internal"},
    # 플랫폼에서는 정상 사용자지만 MOCK 데이터 플랫폼에서 데이터 권한이 정지된 사용자 (데이터 권한은 데이터 플랫폼이 판단)
    {"username": "user_c", "display_name": "데이터 권한 정지 사용자", "role": "user", "department": "부서C", "clearance": "internal"},
    # MCP 사용 허용이 꺼진 사용자 (커넥터 연결·플레이그라운드 호출이 거부되는 것을 시험)
    {"username": "user_d", "display_name": "MCP 사용이 꺼진 사용자", "role": "user", "department": "부서A", "clearance": "internal",
     "mcp_allowed": False},
]
SESSION_COOKIE = "ap_session"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")

# 문서는 데이터 플랫폼 커넥터(dp_docs) 도구로만 읽는다. 커넥터가 없으면 이 도구들은 '사용할 수 없는 도구'로 빠진다
DOC_TOOLS = ["dp_docs__search_documents", "dp_docs__read_document"]

# 페르소나별 권한 차이를 바로 시험할 수 있는 데모 에이전트 (최초 1회만 생성, 지워도 다시 만들지 않음)
DEMO_AGENTS = [
    {
        "owner": "user_a", "name": "[데모] 부서A 관제 도우미", "visibility": "public",
        "description": "부서A 장비 매뉴얼·회사 표준(데이터 플랫폼 문서) 검색과 계산. 부서A 매뉴얼은 데이터 플랫폼이 부서A 에게만 보여줍니다.",
        "tools": ["calculator", "get_current_time", *DOC_TOOLS],
        "doc_collections": ["dept_a_manuals", "standards"],
    },
    {
        "owner": "admin", "name": "[데모] 관리자 운영 도우미", "visibility": "public",
        "description": "관리자 전용 플랫폼 현황 도구. 관리자가 아니면 도구가 제외됩니다.",
        "tools": ["get_platform_status", "get_current_time"],
    },
    {
        "owner": "admin", "name": "[데모] 사내 규정 안내", "visibility": "public",
        "description": "회사 표준 문서(정보보안·개인정보·AI 사용·데이터 분류·개발·장애 대응·문서 작성 규정)를 근거로 규정 질문에 답합니다.",
        "tools": DOC_TOOLS, "doc_collections": ["standards"],
    },
]
DEMO_PROMPT = ("너는 사내 업무 도우미다. 데이터는 반드시 도구로 확인하고, 규정·매뉴얼은 문서 검색 도구로 확인해 근거 문서 ID 를 밝힌다. "
               "필요한 도구가 없거나 권한이 없다는 결과를 받으면 추측하지 말고 '권한이 없어 조회할 수 없다'고 사용자에게 알린다. "
               "짧고 정확하게 한국어로 답한다.")


def generate_api_key() -> str:
    return "ap_" + secrets.token_urlsafe(32)


def hash_api_key(key: str) -> str:
    # DB 에는 해시만 저장한다. 원문 키는 발급 시 한 번만 응답으로 돌려준다
    return hashlib.sha256(key.encode()).hexdigest()


def key_mark(user: User) -> str:
    """세션·토큰을 그 사용자의 '현재 API 키'에 묶는 표식. 키를 재발급하면 이전 표식의 세션·토큰은 모두 무효가 된다."""
    return user.api_key_hash[:16]


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def same_origin(request: Request) -> bool:
    """브라우저가 '같은 출처(스킴·호스트·포트까지 같음)'의 화면에서 보낸 요청인가.

    SameSite 쿠키는 포트를 구분하지 않아 같은 호스트의 다른 포트·같은 도메인의 다른 사이트에서 온 요청에도 붙는다 → 출처를 한 번 더 본다.
    Sec-Fetch-Site 는 HTTPS·localhost 에서만 오므로, 없으면 Origin 을 이 서버 주소(Host)나 허용 출처(PORTAL_ORIGINS)와 비교한다.
    둘 다 없으면 (브라우저가 아닌 호출이 쿠키를 쓴 경우) 거부한다.
    """
    site = request.headers.get("sec-fetch-site")
    if site is not None and site != "same-origin":
        return False
    origin = request.headers.get("origin")
    if origin is None:
        return site == "same-origin"
    allowed = {o.strip().rstrip("/") for o in PORTAL_ORIGINS.split(",") if o.strip()}
    allowed.add(f"{request.url.scheme}://{request.headers.get('host', '')}")
    p = urlparse(origin)
    return f"{p.scheme}://{p.netloc}" in allowed


def create_session(session: Session, user: User) -> str:
    """웹 화면 로그인 세션을 만들고 쿠키에 넣을 토큰을 돌려준다 (DB 에는 해시만). commit 은 호출한 쪽이."""
    session.query(WebSession).filter(WebSession.expires_at < time.time()).delete()
    token = "ws_" + secrets.token_urlsafe(32)
    session.add(WebSession(token_hash=_hash(token), user_id=user.id, key_mark=key_mark(user),
                           expires_at=time.time() + SESSION_TTL_HOURS * 3600))
    return token


def delete_session(session: Session, token: str) -> int | None:
    """세션을 지우고 그 세션의 사용자 ID 를 돌려준다 (없는 세션이면 None). commit 은 호출한 쪽이."""
    row = session.scalar(select(WebSession).where(WebSession.token_hash == _hash(token)))
    if row is None:
        return None
    session.delete(row)
    return row.user_id


def _session_user(session: Session, request: Request) -> User | None:
    """세션 쿠키의 사용자. 쿠키가 없으면 None, 있는데 쓸 수 없으면 401·403."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    row = session.scalar(select(WebSession).where(WebSession.token_hash == _hash(token)))
    user = session.get(User, row.user_id) if row is not None and row.expires_at >= time.time() else None
    if user is None or not user.is_active or row.key_mark != key_mark(user):
        raise HTTPException(401, "로그인이 만료됐습니다. 다시 로그인하세요")
    if request.method not in SAFE_METHODS and not same_origin(request):
        audit.record(session, user, "auth.failed", outcome="denied",
                     detail={"reason": "cross_origin", "origin": request.headers.get("origin"),
                             "sec_fetch_site": request.headers.get("sec-fetch-site")})
        raise HTTPException(403, "다른 출처에서 온 요청은 받지 않습니다")
    return user


def get_current_user(
    request: Request,
    api_key: str | None = Security(api_key_header),
    username: str | None = Security(user_header),
    session: Session = Depends(get_session),
) -> User:
    if api_key:
        user = session.scalar(select(User).where(User.api_key_hash == hash_api_key(api_key)))
        reason = "unknown_key"
    elif AUTH_MODE == "mock" and username:
        user = session.scalar(select(User).where(User.username == username))
        reason = "unknown_user"
    elif (user := _session_user(session, request)) is not None:
        return user
    else:
        raise HTTPException(401, "로그인이 필요합니다" + (" (X-User 헤더 또는 X-API-Key)" if AUTH_MODE == "mock" else " (X-API-Key)"))
    if user is None or not user.is_active:
        audit.record(session, user, "auth.failed", outcome="denied",
                     detail={"reason": "inactive_user" if user else reason, **({"username": username} if username else {})})
        raise HTTPException(401, "등록되지 않았거나 비활성화된 사용자입니다")
    return user


def require_roles(*roles: str):
    def dependency(user: User = Depends(get_current_user), session: Session = Depends(get_session)) -> User:
        if user.role not in roles:
            audit.record(session, user, "authz.denied", outcome="denied", detail={"required_roles": list(roles)})
            raise HTTPException(403, f"권한이 없습니다 (필요 역할: {', '.join(roles)})")
        return user

    return dependency


def _new_user(**fields) -> User:
    # mock 모드 사용자도 키 컬럼은 채운다 (원문을 버리므로 키로는 로그인할 수 없음)
    return User(api_key_hash=hash_api_key(generate_api_key()), **fields)


def bootstrap(session: Session) -> None:
    """시작 시 초기 데이터를 맞춘다. 모두 '없을 때만 생성'이라 여러 번 실행해도 안전하다."""
    first_run = not session.scalar(select(func.count()).select_from(User))
    if first_run:
        key = ADMIN_API_KEY or generate_api_key()
        admin = User(username="admin", display_name="관리자", role="admin", department="플랫폼팀",
                     clearance="confidential", api_key_hash=hash_api_key(key), mcp_allowed=True)
        session.add(admin)
        session.flush()
        # 거버넌스 도입 이전에 만든 에이전트·대화: 관리자 소유로 넘기고, 에이전트는 기존처럼 모두가 쓸 수 있게 public
        legacy_agents = session.scalars(select(Agent).where(Agent.owner_id.is_(None))).all()
        for agent in legacy_agents:
            agent.owner_id = admin.id
            agent.visibility = agent.visibility or "public"
        legacy_convs = session.scalars(select(Conversation).where(Conversation.user_id.is_(None))).all()
        for conv in legacy_convs:
            conv.user_id = admin.id
        audit.record(session, admin, "system.bootstrap", target_type="user", target_id=admin.id, commit=False,
                     detail={"legacy_agents": len(legacy_agents), "legacy_conversations": len(legacy_convs)})
        if AUTH_MODE != "mock" and not ADMIN_API_KEY:
            INITIAL_ADMIN_KEY_FILE.write_text(key + "\n", encoding="utf-8")
            log.warning("초기 관리자 API 키를 %s 에 저장했습니다. 안전한 곳에 옮긴 뒤 파일을 삭제하세요.", INITIAL_ADMIN_KEY_FILE)

    if AUTH_MODE == "mock":
        log.warning("AUTH_MODE=mock: X-User 헤더만으로 누구든 아무 사용자(관리자 포함)로 행세할 수 있습니다. 테스트 전용입니다.")
        users = {u.username: u for u in session.scalars(select(User))}
        for p in PERSONAS:
            if p["username"] not in users:
                users[p["username"]] = _new_user(**{"mcp_allowed": True, **p})
                session.add(users[p["username"]])
            elif p["username"] == "admin" and not users["admin"].department:
                users["admin"].department = p["department"]  # 이전 버전에서 만든 관리자 보정
            if users[p["username"]].mcp_allowed is None:
                # MCP 사용 허용이 생기기 전에 만든 테스트 사용자: 시험할 수 있게 켠다 (관리자가 끈 값 False 는 건드리지 않음)
                users[p["username"]].mcp_allowed = p.get("mcp_allowed", True)
        session.flush()

        # 데모 에이전트는 이름별로 한 번만 만든다 (사용자가 지운 데모는 다시 만들지 않음, 새로 추가된 데모만 생성)
        seeded = set(get_setting(session, "demo_seeded_names") or
                     ([d["name"] for d in DEMO_AGENTS[:3]] if get_setting(session, "demo_seeded") else []))
        names = set(session.scalars(select(Agent.name)))
        for d in DEMO_AGENTS:
            if d["name"] in seeded:
                continue
            if d["name"] not in names:
                session.add(Agent(name=d["name"], description=d["description"], system_prompt=DEMO_PROMPT,
                                  model=DEFAULT_MODEL, reasoning_effort=DEFAULT_REASONING_EFFORT, tools=d["tools"],
                                  visibility=d["visibility"], owner_id=users[d["owner"]].id,
                                  doc_collections=d.get("doc_collections")))
            seeded.add(d["name"])
        set_setting(session, "demo_seeded_names", sorted(seeded))

        # 데모 에이전트의 MCP 공개 상태를 한 번만 맞춘다: 대부분 승인됨, 관리자 소유 하나는 '승인 대기'(다른 관리자가 승인하는 흐름 시험)
        if not get_setting(session, "demo_mcp_seeded"):
            session.flush()
            for agent in session.scalars(select(Agent).where(Agent.name.in_([d["name"] for d in DEMO_AGENTS]))):
                if agent.mcp_status is not None:
                    continue
                agent.mcp_requested_by = agent.owner.username if agent.owner else "admin"
                if agent.name == DEMO_AGENTS[1]["name"]:
                    agent.mcp_status = "pending"
                else:
                    agent.mcp_status, agent.mcp_decided_at = "approved", utcnow()
                    agent.mcp_decided_by = "admin2" if agent.mcp_requested_by != "admin2" else "admin"
                    agent.mcp_approved_hash = mcp_fingerprint(agent)
            set_setting(session, "demo_mcp_seeded", True)

    ensure_tool_policies(session)
    if get_setting(session, "daily_token_limit") is None:
        set_setting(session, "daily_token_limit", default_token_limit(session))
    session.commit()
