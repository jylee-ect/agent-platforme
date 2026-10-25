"""관리자가 화면에서 바꾸는 거버넌스 설정: 도구 사용 권한, 토큰 한도."""
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import DAILY_TOKEN_LIMIT
from .db import AuditLog, Setting, ToolPolicy, User, UserToolOverride
from .policy import ToolPolicyView
from .tools import REGISTRY

# ---------- 도구 권한 ----------


def _default_policy(name: str) -> ToolPolicyView:
    t = REGISTRY[name]
    return ToolPolicyView(name=name, risk=t.risk, enabled=True,
                          allowed_roles=list(t.roles) if t.roles else None,
                          allowed_departments=list(t.departments) if t.departments else None)


def load_tool_policies(session: Session) -> dict[str, ToolPolicyView]:
    policies = {name: _default_policy(name) for name in REGISTRY}
    for row in session.scalars(select(ToolPolicy)):
        if row.tool_name in policies:
            p = policies[row.tool_name]
            p.allowed_roles = row.allowed_roles or None
            p.allowed_departments = row.allowed_departments or None
            p.enabled = row.enabled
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
    for name in REGISTRY:
        if name not in existing:
            d = _default_policy(name)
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
    row.updated_by = actor.username
    return row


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


# 토큰을 쓰는 감사 로그 동작 (채팅 실행, 자동 라우팅 판단)
TOKEN_ACTIONS = ("chat", "route")


def tokens_used_today(session: Session, user: User) -> int:
    return session.scalar(
        select(func.coalesce(func.sum(AuditLog.tokens), 0)).where(
            AuditLog.user_id == user.id, AuditLog.action.in_(TOKEN_ACTIONS), AuditLog.created_at >= today_start_utc()
        )
    )
