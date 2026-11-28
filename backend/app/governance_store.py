"""관리자가 화면에서 바꾸는 거버넌스 설정: 도구 사용 권한, 토큰 한도."""
from datetime import datetime, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .config import DAILY_TOKEN_LIMIT
from .db import AuditLog, OAuthGrant, Setting, ToolPolicy, User, UserToolOverride, WebSession
from .policy import ToolPolicyView
from .tools import REGISTRY

# ---------- 도구 권한 ----------


def _default_policy(t) -> ToolPolicyView:
    return ToolPolicyView(name=t.name, risk=t.risk, enabled=True,
                          allowed_roles=list(t.roles) if t.roles else None,
                          allowed_departments=list(t.departments) if t.departments else None,
                          requires_approval=t.writes)


def load_tool_policies(session: Session) -> dict[str, ToolPolicyView]:
    policies = {name: _default_policy(t) for name, t in list(REGISTRY.items())}
    for row in session.scalars(select(ToolPolicy)):
        if row.tool_name in policies:
            p = policies[row.tool_name]
            p.allowed_roles = row.allowed_roles or None
            p.allowed_departments = row.allowed_departments or None
            p.enabled = row.enabled
            if row.requires_approval is not None:
                p.requires_approval = row.requires_approval
    for o in session.scalars(select(UserToolOverride)):
        if o.tool_name in policies:
            (policies[o.tool_name].user_allow if o.effect == "allow" else policies[o.tool_name].user_deny).add(o.user_id)
    return policies


def user_overrides(session: Session, user_id: int) -> dict[str, str]:
    """{도구: allow|deny}"""
    return {o.tool_name: o.effect for o in session.scalars(select(UserToolOverride).where(UserToolOverride.user_id == user_id))}


def set_user_override(session: Session, user_id: int, tool_name: str, effect: str | None, actor: User) -> None:
    """effect=None 이면 개인 설정을 지우고 역할·부서 규칙을 따른다."""
    row = session.scalar(select(UserToolOverride).where(UserToolOverride.user_id == user_id,
                                                        UserToolOverride.tool_name == tool_name))
    if effect is None:
        if row:
            session.delete(row)
        return
    if row is None:
        row = UserToolOverride(user_id=user_id, tool_name=tool_name)
        session.add(row)
    row.effect = effect
    row.updated_by = actor.username


def ensure_tool_policies(session: Session) -> None:
    """등록된 도구마다 정책 행이 없으면 코드 기본값으로 만든다 (관리자가 바꾼 값은 건드리지 않음)."""
    existing = set(session.scalars(select(ToolPolicy.tool_name)))
    for name, t in list(REGISTRY.items()):
        if name not in existing:
            d = _default_policy(t)
            session.add(ToolPolicy(tool_name=name, allowed_roles=d.allowed_roles,
                                   allowed_departments=d.allowed_departments, enabled=True, updated_by="system"))


def save_tool_policy(session: Session, name: str, changes: dict, actor: User) -> ToolPolicy:
    row = session.get(ToolPolicy, name) or ToolPolicy(tool_name=name)
    session.add(row)
    for key in ("allowed_roles", "allowed_departments"):
        if key in changes:
            setattr(row, key, changes[key] or None)  # 빈 목록 = 제한 없음
    if "enabled" in changes:
        row.enabled = changes["enabled"]
    if "requires_approval" in changes:
        row.requires_approval = changes["requires_approval"]
    row.updated_by = actor.username
    return row


# ---------- MCP 커넥터(OAuth) 토큰 ----------


def revoke_user_grants(session: Session, user_id: int) -> int:
    """사용자의 MCP OAuth 토큰·코드와 웹 화면 로그인 세션을 모두 지운다 (비활성화·삭제·API 키 재발급 때). commit 은 호출한 쪽이."""
    session.execute(delete(WebSession).where(WebSession.user_id == user_id))
    return session.execute(delete(OAuthGrant).where(OAuthGrant.user_id == user_id)).rowcount


# ---------- 설정 · 토큰 한도 ----------


def get_setting(session: Session, key: str, default=None):
    row = session.get(Setting, key)
    return default if row is None else row.value


def set_setting(session: Session, key: str, value) -> None:
    row = session.get(Setting, key)
    if row is None:
        session.add(Setting(key=key, value=value))
    else:
        row.value = value


def default_token_limit(session: Session) -> int:
    return int(get_setting(session, "daily_token_limit", DAILY_TOKEN_LIMIT))


def effective_token_limit(session: Session, user: User) -> tuple[int, str]:
    """(한도, 출처). 한도 0 = 제한 없음. 출처: 'user'(개별 지정) | 'default'(전체 기본값)"""
    if user.daily_token_limit is not None:
        return user.daily_token_limit, "user"
    return default_token_limit(session), "default"


def today_start_utc() -> datetime:
    # '오늘'은 서버 현지 시각 자정부터. DB 에는 UTC 로 저장되므로 UTC 로 바꿔 비교한다
    return datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


# 토큰을 쓰는 감사 로그 동작 (에이전트 실행, 자동 라우팅 판단, 멀티 에이전트 오케스트레이터 판단)
TOKEN_ACTIONS = ("chat", "route", "orchestrate")


def tokens_used_today(session: Session, user: User) -> int:
    # SQLite 는 삭제된 사용자의 id 를 새 사용자에게 다시 줄 수 있다 → 계정 생성 이전 기록은 세지 않는다
    since = today_start_utc()
    if user.created_at:
        created = user.created_at if user.created_at.tzinfo else user.created_at.replace(tzinfo=timezone.utc)
        since = max(since, created)
    return session.scalar(
        select(func.coalesce(func.sum(AuditLog.tokens), 0)).where(
            AuditLog.user_id == user.id, AuditLog.action.in_(TOKEN_ACTIONS), AuditLog.created_at >= since
        )
    )
