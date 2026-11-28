"""플랫폼 운영 도구.

  get_platform_status : 관리자 전용 (역할 단위 권한 시연). 업무 데이터가 아니라 플랫폼 자체 현황이다.

업무 데이터(관제 알람·영업 등) 도구는 플랫폼에 두지 않는다. 데이터는 모두 데이터 플랫폼 커넥터로 가져온다.
"""
from datetime import datetime, timezone

from sqlalchemy import func, select

from ..context import require_tool_context
from ..db import Agent, AuditLog, Conversation, User
from .registry import tool


@tool(
    name="get_platform_status",
    description="[관리자 전용] 플랫폼 현황(사용자·에이전트·대화 수, 오늘 토큰 사용량, 오늘 권한 거부 건수)을 조회한다.",
    parameters={"type": "object", "properties": {}},
    risk="medium",
    roles=("admin",),
)
def get_platform_status():
    s = require_tool_context().session
    midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    count = lambda model: s.scalar(select(func.count()).select_from(model))  # noqa: E731
    return {
        "users": count(User),
        "agents": count(Agent),
        "conversations": count(Conversation),
        "tokens_today": s.scalar(select(func.coalesce(func.sum(AuditLog.tokens), 0))
                                 .where(AuditLog.action == "chat", AuditLog.created_at >= midnight)),
        "denied_events_today": s.scalar(select(func.count()).select_from(AuditLog)
                                        .where(AuditLog.outcome == "denied", AuditLog.created_at >= midnight)),
    }
