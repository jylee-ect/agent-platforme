"""요청 단위 컨텍스트 (감사 로그의 접속 IP, 도구 실행 시 호출자 정보)."""
from contextvars import ContextVar
from dataclasses import dataclass

from sqlalchemy.orm import Session

from .db import User

client_ip: ContextVar[str | None] = ContextVar("client_ip", default=None)


@dataclass
class ToolContext:
    """도구는 에이전트 소유자가 아니라 '대화를 요청한 사용자'의 권한으로 실행된다."""

    user: User
    session: Session
    agent_id: int | None  # 오케스트레이터가 직접 쓰는 도구(파일 만들기)는 None
    conversation_id: int | None
    orchestration_id: int | None = None  # 멀티 에이전트 요청에서 실행 중이면 작업 번호·몇 번째 요청인지
    turn: int | None = None


tool_context: ContextVar[ToolContext | None] = ContextVar("tool_context", default=None)


def require_tool_context() -> ToolContext:
    ctx = tool_context.get()
    if ctx is None:
        raise RuntimeError("도구 실행 컨텍스트가 없습니다")
    return ctx
