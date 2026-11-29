import logging
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from .config import DATABASE_URL, DB_AUTO_CREATE

log = logging.getLogger("agent_platform.db")

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    display_name: Mapped[str] = mapped_column(String(100), default="")
    department: Mapped[str] = mapped_column(String(100), default="")
    role: Mapped[str] = mapped_column(String(20), default="user")  # admin | security | builder | user
    clearance: Mapped[str] = mapped_column(String(20), default="internal")  # public | internal | confidential
    api_key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # 개별 일일 토큰 한도. NULL 이면 전체 기본값(settings.daily_token_limit) 적용, 0 이면 제한 없음
    daily_token_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # MCP 사용 허용 (AI 클라이언트에 커넥터로 연결해 에이전트를 쓰는 것). NULL·False = 허용 안 함 (기본), 관리자가 사람별로 켠다
    mcp_allowed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WebSession(Base):
    """웹 화면(포털) 로그인 세션. 쿠키의 무작위 토큰은 저장하지 않고 SHA-256 해시만 둔다.

    key_mark: 발급 당시 사용자의 API 키 표식. 키를 재발급하면 이전 세션은 행이 남아 있어도 무효 (MCP 토큰과 같은 이중 확인)
    """

    __tablename__ = "web_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    key_mark: Mapped[str] = mapped_column(String(16))
    expires_at: Mapped[float] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ToolPolicy(Base):
    """도구 사용 권한. 행이 없으면 코드에 정의된 기본값(Tool.roles / Tool.departments)을 쓴다."""

    __tablename__ = "tool_policies"

    tool_name: Mapped[str] = mapped_column(String(100), primary_key=True)
    allowed_roles: Mapped[list | None] = mapped_column(JSON, nullable=True)  # NULL = 모든 역할
    allowed_departments: Mapped[list | None] = mapped_column(JSON, nullable=True)  # NULL = 모든 부서
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)  # False = 전사 사용 중지 (kill switch)
    # 실행 전 사람 승인 필요 여부 (NULL = 코드 기본값: 데이터를 바꾸는 도구면 필요)
    requires_approval: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(50), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class UserToolOverride(Base):
    """개인별 도구 권한. 역할·부서 규칙보다 우선한다 (단, 도구 사용 중지는 항상 우선)."""

    __tablename__ = "user_tool_overrides"
    __table_args__ = (UniqueConstraint("user_id", "tool_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    tool_name: Mapped[str] = mapped_column(String(100))
    effect: Mapped[str] = mapped_column(String(10))  # allow | deny
    updated_by: Mapped[str | None] = mapped_column(String(50), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Connector(Base):
    """외부 시스템 연결. 동기화하면 그 시스템의 기능을 플랫폼 도구('<name>__<원래 이름>')로 등록한다.

    비밀값(토큰)은 DB 에 저장하지 않고 '환경변수 이름'만 저장한다. 호출할 때 환경변수에서 읽는다.
    """

    __tablename__ = "connectors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(30), unique=True)  # 도구 이름 접두어 (영문 소문자·숫자·_)
    display_name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    type: Mapped[str] = mapped_column(String(20))  # mcp | openapi
    url: Mapped[str] = mapped_column(String(500))  # mcp: 서버 엔드포인트 / openapi: 명세(JSON) 주소
    base_url: Mapped[str | None] = mapped_column(String(500), nullable=True)  # openapi: 실제 호출 주소 (없으면 명세에서)
    auth_header: Mapped[str | None] = mapped_column(String(100), nullable=True)  # 예: Authorization, X-API-Token
    auth_prefix: Mapped[str | None] = mapped_column(String(50), nullable=True)  # 예: "Bearer "
    secret_env: Mapped[str | None] = mapped_column(String(100), nullable=True)  # 비밀값이 든 환경변수 이름
    forward_user: Mapped[bool] = mapped_column(Boolean, default=True)  # 요청자 아이디·부서를 헤더로 전달
    # 요청자 신원 서명 토큰(X-Platform-Identity)의 비밀값이 든 환경변수 이름. 데이터 권한을 하위 시스템이 판단할 때 사용
    identity_secret_env: Mapped[str | None] = mapped_column(String(100), nullable=True)
    allow_write: Mapped[bool] = mapped_column(Boolean, default=False)  # openapi: GET 외 API 도 가져올지
    default_risk: Mapped[str] = mapped_column(String(10), default="medium")
    default_roles: Mapped[list | None] = mapped_column(JSON, nullable=True)  # 새로 발견된 도구의 기본 허용 역할
    default_departments: Mapped[list | None] = mapped_column(JSON, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # 마지막 동기화 결과 {"tools": [...], "base_url": 실제 호출 주소(openapi)} — 서버 재시작 시 네트워크 없이 도구 등록
    tools_cache: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="never")  # ok | error | never
    status_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 등록 승인: 제작자·관리자가 요청(pending) → 요청자가 아닌 관리자가 승인(approved)해야 도구로 등록 (NULL = 이전 버전에서 등록, 승인으로 간주)
    approval_status: Mapped[str | None] = mapped_column(String(20), nullable=True)  # pending | approved | rejected
    requested_by: Mapped[str | None] = mapped_column(String(50), nullable=True)  # 등록·연결 정보 변경을 요청한 사람 (승인 불가)
    approved_by: Mapped[str | None] = mapped_column(String(50), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 도구 설명 검토: {원래 도구 이름: {"hash": 설명·입력 형식 해시, "status": approved|pending|rejected, "by": 검토자}}
    # 설명이 처음 보이거나 바뀐 도구는 관리자가 검토하기 전까지 등록하지 않는다 (도구 설명을 통한 프롬프트 주입 방지)
    tool_reviews: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[object] = mapped_column(JSON)


class Agent(Base):
    __tablename__ = "agents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    model: Mapped[str] = mapped_column(String(100))
    temperature: Mapped[float | None] = mapped_column(nullable=True)
    reasoning_effort: Mapped[str | None] = mapped_column(String(20), nullable=True)
    tools: Mapped[list[str]] = mapped_column(JSON, default=list)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    visibility: Mapped[str | None] = mapped_column(String(20), nullable=True, default="private")  # private | department | public
    # 공개 범위와 별개로 이 에이전트를 볼 수 있는 개인 (아이디 목록)
    shared_users: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # 이 에이전트가 검색할 데이터 플랫폼 문서 컬렉션 (NULL·빈 목록 = 제한 없음). 실행 시 문서 도구의 collections 인자로 고정
    doc_collections: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # MCP 공개: 이 에이전트를 MCP 서버로 내보낼지 (답변이 외부 AI 클라이언트로 전달됨). 공개 범위(visibility)와 별개.
    # 제작자·관리자가 요청(pending) → 요청자가 아닌 관리자가 승인(approved). NULL·none = 공개 안 함 (기본)
    mcp_status: Mapped[str | None] = mapped_column(String(20), nullable=True)  # none | pending | approved | rejected
    mcp_requested_by: Mapped[str | None] = mapped_column(String(50), nullable=True)
    mcp_decided_by: Mapped[str | None] = mapped_column(String(50), nullable=True)
    mcp_decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mcp_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 승인 당시의 도구·문서 범위 지문. 승인 뒤 이 구성이 바뀌면 다시 승인받아야 한다 (승인받고 도구를 바꿔 끼우는 것 방지)
    mcp_approved_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    owner: Mapped[User | None] = relationship()
    conversations: Mapped[list["Conversation"]] = relationship(
        back_populates="agent", cascade="all, delete-orphan"
    )


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    agent_id: Mapped[int] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(200), default="새 대화")
    # chat | route | schedule | webhook | delegated(멀티 에이전트가 맡긴 작업) | mcp(외부 MCP 클라이언트) (NULL = chat)
    # 승인 대기 중인 도구 호출이 있으면 새 메시지를 받지 않는다 (tool_approvals.status = pending)
    source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    agent: Mapped[Agent] = relationship(back_populates="conversations")
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", order_by="Message.id"
    )


class Message(Base):
    """OpenAI chat 메시지 형식을 그대로 저장한다 (대화 이력을 그대로 재생하기 위함)."""

    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(20))  # user | assistant | tool
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    tool_calls: Mapped[list | None] = mapped_column(JSON, nullable=True)
    tool_call_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 최종 답변 메시지 → 실행 추적 (피드백 대상)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")

    def to_openai(self) -> dict:
        msg: dict = {"role": self.role, "content": self.content}
        if self.tool_calls:
            msg["tool_calls"] = self.tool_calls
        if self.tool_call_id:
            msg["tool_call_id"] = self.tool_call_id
        return msg


class Schedule(Base):
    """정해진 시각에 요청(prompt)을 실행한다. agent_id 가 없으면 실행할 때마다 자동 라우팅한다.

    실행은 항상 소유자 권한으로 한다 (실행 시점에 활성 여부·토큰 한도·도구 권한을 다시 확인).
    """

    __tablename__ = "schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    prompt: Mapped[str] = mapped_column(Text)
    agent_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # NULL = 자동 라우팅
    schedule_type: Mapped[str] = mapped_column(String(20))  # once | interval | daily
    run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # once
    interval_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)  # interval
    daily_time: Mapped[str | None] = mapped_column(String(5), nullable=True)  # daily, "HH:MM" 서버 현지 시각
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    owner: Mapped[User] = relationship()
    runs: Mapped[list["ScheduleRun"]] = relationship(
        back_populates="schedule", cascade="all, delete-orphan", order_by="ScheduleRun.id.desc()"
    )


class ScheduleRun(Base):
    __tablename__ = "schedule_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    schedule_id: Mapped[int] = mapped_column(ForeignKey("schedules.id", ondelete="CASCADE"), index=True)
    trigger: Mapped[str] = mapped_column(String(20))  # scheduler | manual
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="running")  # success | no_agent | failed | skipped
    agent_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    agent_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    route_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[float | None] = mapped_column(nullable=True)
    conversation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    orchestration_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 멀티 에이전트 실행
    reply_preview: Mapped[str | None] = mapped_column(Text, nullable=True)  # 소유자에게만 노출
    tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    schedule: Mapped[Schedule] = relationship(back_populates="runs")


class Orchestration(Base):
    """멀티 에이전트 작업. 오케스트레이터가 여러 에이전트에게 일을 나눠 맡기고 결과를 종합한다.

    messages 는 오케스트레이터 시점의 OpenAI 메시지(사용자 요청, call_agent 호출, 에이전트 결과, 최종 답변)다.
    에이전트별 실행은 각자 대화(source=delegated)로 남고, 위임 내역은 orchestration_steps 에 남는다.
    """

    __tablename__ = "orchestrations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(200), default="새 요청")
    source: Mapped[str] = mapped_column(String(20), default="route")  # route | schedule | webhook
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | success | error
    messages: Mapped[list] = mapped_column(JSON, default=list)
    tokens: Mapped[int] = mapped_column(Integer, default=0)  # 오케스트레이터 + 에이전트 전체
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    steps: Mapped[list["OrchestrationStep"]] = relationship(
        back_populates="orchestration", cascade="all, delete-orphan", order_by="OrchestrationStep.id"
    )


class OrchestrationStep(Base):
    """에이전트 1회 위임 = 1행. 화면의 '협업 과정'과 추적용."""

    __tablename__ = "orchestration_steps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    orchestration_id: Mapped[int] = mapped_column(ForeignKey("orchestrations.id", ondelete="CASCADE"), index=True)
    turn: Mapped[int] = mapped_column(Integer)  # 몇 번째 사용자 요청에서 나온 위임인지
    agent_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    agent_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    task: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20))  # success | error | denied | limit
    conversation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 이 에이전트 실행의 추적 (run_traces)
    reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    tools_called: Mapped[list | None] = mapped_column(JSON, nullable=True)
    blocked_tools: Mapped[list | None] = mapped_column(JSON, nullable=True)
    tokens: Mapped[int] = mapped_column(Integer, default=0)
    elapsed_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    orchestration: Mapped[Orchestration] = relationship(back_populates="steps")


class Webhook(Base):
    """외부 시스템 이벤트 → 에이전트 실행 입구. 토큰(해시만 저장)으로 인증하고 소유자 권한으로 실행한다.

    agent_id 가 없으면 멀티 에이전트(오케스트레이터)가 알맞은 에이전트들을 골라 처리한다.
    """

    __tablename__ = "webhooks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    token_hash: Mapped[str] = mapped_column(String(64))
    token_hint: Mapped[str] = mapped_column(String(10), default="")  # 토큰 끝 4자리 (어떤 토큰인지 식별용)
    agent_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # NULL = 멀티 에이전트
    prompt_template: Mapped[str] = mapped_column(Text)  # {payload} 자리에 이벤트 데이터가 들어감
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    max_per_minute: Mapped[int] = mapped_column(Integer, default=10)
    # 승인이 필요한 도구(데이터를 바꾸는 도구)를 막을지. 웹훅에는 승인할 사람이 없으므로 기본은 차단 (NULL = 차단)
    block_write_tools: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=True)
    last_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    owner: Mapped[User] = relationship()
    events: Mapped[list["WebhookEvent"]] = relationship(
        back_populates="webhook", cascade="all, delete-orphan", order_by="WebhookEvent.id.desc()"
    )


class WebhookEvent(Base):
    """수신한 이벤트 1건. 이벤트 본문은 실행 결과 대화에만 남고, 여기에는 크기·최상위 키만 남긴다."""

    __tablename__ = "webhook_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    webhook_id: Mapped[int] = mapped_column(ForeignKey("webhooks.id", ondelete="CASCADE"), index=True)
    trigger: Mapped[str] = mapped_column(String(20), default="external")  # external | test
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="accepted")  # accepted | running | success | no_agent | failed | skipped
    payload_bytes: Mapped[int] = mapped_column(Integer, default=0)
    payload_keys: Mapped[list | None] = mapped_column(JSON, nullable=True)
    client_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    agents: Mapped[list | None] = mapped_column(JSON, nullable=True)  # 실행에 참여한 에이전트 이름
    orchestration_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    conversation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reply_preview: Mapped[str | None] = mapped_column(Text, nullable=True)  # 소유자에게만 노출
    tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    webhook: Mapped[Webhook] = relationship(back_populates="events")


class RunTrace(Base):
    """실행 추적: 에이전트 실행 1회(kind=chat) 또는 멀티 에이전트 요청 1건(kind=orchestrate)의 단계별 기록.

    events: 모델 호출(llm)·도구 실행(tool)·승인(approval)·위임(delegate) 순서대로. 도구 인자·결과 일부가 들어가므로
    본문은 실행한 본인만 보고, 관리자에게는 메타데이터(단계 종류·시간·토큰·상태)만 보인다.
    피드백(👍/👎)은 이 실행의 최종 답변에 대해 본인이 남긴다.
    """

    __tablename__ = "run_traces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), default="chat")  # chat | orchestrate
    source: Mapped[str | None] = mapped_column(String(20), nullable=True)  # chat | route | schedule | webhook | delegated
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    agent_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    agent_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    conversation_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    orchestration_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    turn: Mapped[int | None] = mapped_column(Integer, nullable=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | success | error | awaiting_approval
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    elapsed_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    events: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1 = 👍, -1 = 👎
    feedback_comment: Mapped[str | None] = mapped_column(Text, nullable=True)  # 관리자에게 공개 (개선 목적)
    feedback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ToolApproval(Base):
    """승인이 필요한 도구 호출 1건. 승인 전에는 실행하지 않고 대화가 멈춰 있다 (사람 승인, human-in-the-loop)."""

    __tablename__ = "tool_approvals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    agent_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tool_call_id: Mapped[str] = mapped_column(String(100))
    tool: Mapped[str] = mapped_column(String(100))
    arguments: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | approved | rejected
    result_preview: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class GeneratedFile(Base):
    """에이전트가 답변 내용으로 만든 파일 (Word·Excel). 파일 바이트가 아니라 내용(spec)을 저장하고 내려받을 때 만든다.

    대화 기록과 같은 성격이라 만든 본인만 내려받는다 (관리자도 불가). 대화·멀티 에이전트 작업을 지우면 함께 지운다.
    """

    __tablename__ = "generated_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    agent_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    conversation_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    orchestration_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    turn: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kind: Mapped[str] = mapped_column(String(10))  # docx | xlsx
    filename: Mapped[str] = mapped_column(String(200))  # 확장자 포함
    spec: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class OAuthClient(Base):
    """MCP 커넥터(Claude 등)가 동적 등록(RFC 7591)한 OAuth 클라이언트. 등록 정보 전체를 JSON 으로 둔다."""

    __tablename__ = "oauth_clients"

    client_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    client_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    info: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class OAuthGrant(Base):
    """MCP OAuth 의 일회용 값과 토큰. 원문은 저장하지 않고 SHA-256 해시만 둔다.

    kind: pending(로그인 화면 대기 중인 인가 요청) → code(인가 코드, 1회용) → access / refresh(같은 family_id)
    """

    __tablename__ = "oauth_grants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(10), index=True)  # pending | code | access | refresh
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    family_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)  # 같은 로그인에서 나온 토큰 묶음
    client_id: Mapped[str] = mapped_column(String(100), index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    scopes: Mapped[list] = mapped_column(JSON, default=list)
    resource: Mapped[str | None] = mapped_column(String(500), nullable=True)
    params: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # pending·code: redirect_uri, state, PKCE 등
    expires_at: Mapped[float] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditLog(Base):
    """감사 로그. 메시지 본문은 저장하지 않고 메타데이터만 남긴다.

    사용자가 삭제돼도 기록이 남도록 user_id 에 FK 를 걸지 않고 username 을 함께 저장한다.
    """

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    username: Mapped[str | None] = mapped_column(String(50), nullable=True)
    action: Mapped[str] = mapped_column(String(50), index=True)
    target_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    outcome: Mapped[str] = mapped_column(String(20), default="success")  # success | denied | error
    tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    client_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)


def ensure_database() -> None:
    """PostgreSQL 데이터베이스가 없으면 만든다. SQLite 는 파일이 자동으로 생기므로 할 일 없음."""
    url = make_url(DATABASE_URL)
    if not DB_AUTO_CREATE or url.get_backend_name() != "postgresql" or not url.database:
        return
    # 대상 DB가 없으면 접속 자체가 안 되므로, 기본 관리용 DB(postgres)에 붙어 확인한다
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            if conn.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": url.database}):
                return
            name = url.database.replace('"', '""')
            conn.execute(text(f'CREATE DATABASE "{name}" ENCODING \'UTF8\''))
            log.warning("데이터베이스 %s 가 없어 새로 만들었습니다.", url.database)
    finally:
        admin.dispose()


def init_db() -> None:
    ensure_database()
    Base.metadata.create_all(engine)
    # 마이그레이션 도구 도입 전까지: 기존 테이블에 없는 컬럼만 추가한다 (nullable 컬럼 전용)
    inspector = inspect(engine)
    for table in Base.metadata.sorted_tables:
        existing = {c["name"] for c in inspector.get_columns(table.name)}
        for col in table.columns:
            if col.name not in existing and col.nullable:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {col.name} {col.type.compile(engine.dialect)}"))


def get_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
