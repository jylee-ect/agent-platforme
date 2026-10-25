"""거버넌스 테스트용 MOCK 도구 (실제 시스템과 연결되지 않은 가짜 데이터).

  get_security_alarm_summary : 부서A 전용 (부서 단위 권한 시연)
  get_sales_pipeline         : 부서B 전용
  get_platform_status        : 관리자 전용 (역할 단위 권한 시연)
"""
import random
from datetime import date as date_cls
from datetime import datetime, timezone

from sqlalchemy import func, select

from ..context import require_tool_context
from ..db import Agent, AuditLog, Conversation, User
from .registry import tool

MOCK_NOTE = "※ MOCK 데이터입니다 (실제 시스템과 연결되지 않음)"


@tool(
    name="get_security_alarm_summary",
    description="[부서A 전용] 지정한 날짜의 보안 관제 알람 현황(유형별 건수, 알람이 많은 사이트)을 조회한다.",
    parameters={
        "type": "object",
        "properties": {"date": {"type": "string", "description": "YYYY-MM-DD (생략 시 오늘)"}},
    },
    risk="medium",
    departments=("부서A",),
)
def get_security_alarm_summary(date: str | None = None):
    day = date or date_cls.today().isoformat()
    rng = random.Random(f"alarm-{day}")  # 같은 날짜는 같은 값
    alarms = {"침입": rng.randint(0, 6), "화재": rng.randint(0, 2), "오작동": rng.randint(8, 30),
              "통신두절": rng.randint(0, 5), "비상버튼": rng.randint(0, 3)}
    sites = [f"사이트-{rng.randint(100, 999)}" for _ in range(3)]
    return {"date": day, "monitored_sites": 128, "alarms": alarms, "total": sum(alarms.values()),
            "top_sites": sites, "note": MOCK_NOTE}


@tool(
    name="get_sales_pipeline",
    description="[부서B 전용] 분기별 영업 파이프라인(단계별 건수·예상 금액)을 조회한다.",
    parameters={
        "type": "object",
        "properties": {"quarter": {"type": "string", "description": "예: 2026-Q4 (생략 시 이번 분기)"}},
    },
    risk="medium",
    departments=("부서B",),
)
def get_sales_pipeline(quarter: str | None = None):
    today = date_cls.today()
    q = quarter or f"{today.year}-Q{(today.month - 1) // 3 + 1}"
    rng = random.Random(f"sales-{q}")
    stages = {"리드": rng.randint(40, 80), "제안": rng.randint(15, 35), "협상": rng.randint(5, 15), "계약": rng.randint(2, 8)}
    return {"quarter": q, "stages": stages, "expected_amount_krw": rng.randint(8, 30) * 100_000_000, "note": MOCK_NOTE}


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
