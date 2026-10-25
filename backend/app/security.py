"""인증과 초기 데이터.

사용자 식별 (SSO 도입 시 get_current_user 만 교체):
  - X-API-Key : 외부 시스템 연동용 키 (모든 모드)
  - X-User    : 아이디만으로 식별 (AUTH_MODE=mock 일 때만. 비밀값이 없으므로 테스트 전용)
"""
import hashlib
import logging
import secrets

from fastapi import Depends, HTTPException, Security
from fastapi.security import APIKeyHeader
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import audit
from .config import ADMIN_API_KEY, AUTH_MODE, DEFAULT_MODEL, DEFAULT_REASONING_EFFORT, INITIAL_ADMIN_KEY_FILE
from .db import Agent, Conversation, User, get_session
from .governance_store import default_token_limit, ensure_tool_policies, get_setting, set_setting

log = logging.getLogger("agent_platform")

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="외부 연동용 API 키")
user_header = APIKeyHeader(name="X-User", auto_error=False, description="(mock 모드) 사용자 아이디. 예: admin, user_a")

# 거버넌스 테스트용 페르소나 (AUTH_MODE=mock 일 때 자동 생성)
PERSONAS = [
    {"username": "admin", "display_name": "관리자", "role": "admin", "department": "플랫폼팀", "clearance": "confidential"},
    {"username": "user_a", "display_name": "사용자 (부서A 제작자)", "role": "builder", "department": "부서A", "clearance": "internal"},
    {"username": "user_a2", "display_name": "같은 부서 사용자", "role": "user", "department": "부서A", "clearance": "internal"},
    {"username": "user_b", "display_name": "다른 부서 사용자", "role": "user", "department": "부서B", "clearance": "internal"},
]

# 페르소나별 권한 차이를 바로 시험할 수 있는 데모 에이전트 (최초 1회만 생성, 지워도 다시 만들지 않음)
DEMO_AGENTS = [
    {
        "owner": "user_a", "name": "[데모] 부서A 관제 도우미", "visibility": "public",
        "description": "부서A 전용 알람 조회 도구 + 표준 문서. 다른 부서 사용자는 알람 도구를 쓸 수 없습니다.",
        "tools": ["get_security_alarm_summary", "calculator", "list_company_standards",
                  "search_company_standards", "read_company_standard"],
    },
    {
        "owner": "admin", "name": "[데모] 부서B 영업 도우미", "visibility": "public",
        "description": "부서B 전용 영업 파이프라인 도구. 부서B 사용자만 데이터를 조회할 수 있습니다.",
        "tools": ["get_sales_pipeline", "calculator"],
    },
    {
        "owner": "admin", "name": "[데모] 관리자 운영 도우미", "visibility": "public",
        "description": "관리자 전용 플랫폼 현황 도구. 관리자가 아니면 도구가 제외됩니다.",
        "tools": ["get_platform_status", "get_current_time"],
    },
    {
        "owner": "admin", "name": "[데모] 사내 규정 안내", "visibility": "public",
        "description": "회사 표준 문서(정보보안·개인정보·AI 사용·데이터 분류·개발·문서 작성 규정)를 근거로 규정 질문에 답합니다.",
        "tools": ["list_company_standards", "search_company_standards", "read_company_standard"],
    },
]
DEMO_PROMPT = ("너는 사내 업무 도우미다. 데이터는 반드시 도구로 확인하고, 규정은 표준 문서 도구로 확인해 근거 문서 ID 를 밝힌다. "
               "필요한 도구가 없거나 권한이 없다는 결과를 받으면 추측하지 말고 '권한이 없어 조회할 수 없다'고 사용자에게 알린다. "
               "짧고 정확하게 한국어로 답한다.")


def generate_api_key() -> str:
    return "ap_" + secrets.token_urlsafe(32)


def hash_api_key(key: str) -> str:
    # DB 에는 해시만 저장한다. 원문 키는 발급 시 한 번만 응답으로 돌려준다
    return hashlib.sha256(key.encode()).hexdigest()


def get_current_user(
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
                     clearance="confidential", api_key_hash=hash_api_key(key))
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
                users[p["username"]] = _new_user(**p)
                session.add(users[p["username"]])
            elif p["username"] == "admin" and not users["admin"].department:
                users["admin"].department = p["department"]  # 이전 버전에서 만든 관리자 보정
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
                                  visibility=d["visibility"], owner_id=users[d["owner"]].id))
            seeded.add(d["name"])
        set_setting(session, "demo_seeded_names", sorted(seeded))

    ensure_tool_policies(session)
    if get_setting(session, "daily_token_limit") is None:
        set_setting(session, "daily_token_limit", default_token_limit(session))
    session.commit()
