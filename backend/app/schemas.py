from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["admin", "builder", "user"]
Clearance = Literal["public", "internal", "confidential"]
Visibility = Literal["private", "department", "public"]


# ---------- 사용자 ----------

class UserCreate(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9._-]{2,50}$")
    display_name: str = ""
    department: str = ""
    role: Role = "user"
    clearance: Clearance = "internal"
    daily_token_limit: int | None = Field(default=None, ge=0, description="NULL = 전체 기본값, 0 = 제한 없음")


class UserUpdate(BaseModel):
    display_name: str | None = None
    department: str | None = None
    role: Role | None = None
    clearance: Clearance | None = None
    is_active: bool | None = None
    daily_token_limit: int | None = Field(default=None, ge=0, description="null 로 보내면 전체 기본값으로 되돌림")


class Persona(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    username: str
    display_name: str
    department: str
    role: str
    clearance: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    display_name: str
    department: str
    role: str
    clearance: str
    is_active: bool
    daily_token_limit: int | None = Field(description="개별 한도 (NULL = 전체 기본값 적용)")
    created_at: datetime


class UserWithKey(UserOut):
    api_key: str = Field(description="외부 연동용 키. 발급 시 한 번만 표시되고 서버에는 해시만 저장됩니다.")


class MeOut(UserOut):
    tokens_today: int
    effective_token_limit: int = Field(description="실제 적용 한도 (0 = 제한 없음)")
    token_limit_source: str = Field(description="user = 개별 지정, default = 전체 기본값")


class UsageOut(BaseModel):
    user_id: int | None
    username: str | None
    department: str | None
    requests: int
    tokens: int
    effective_token_limit: int | None


class ToolPolicyOut(BaseModel):
    name: str
    description: str
    risk: str
    allowed_roles: list[str] | None = Field(description="NULL = 모든 역할")
    allowed_departments: list[str] | None = Field(description="NULL = 모든 부서")
    enabled: bool


class ToolPolicyUpdate(BaseModel):
    allowed_roles: list[Role] | None = None
    allowed_departments: list[str] | None = None
    enabled: bool | None = None


class SettingsOut(BaseModel):
    daily_token_limit: int = Field(description="전체 기본 일일 토큰 한도 (0 = 제한 없음)")


class SettingsUpdate(BaseModel):
    daily_token_limit: int = Field(ge=0)


# ---------- 에이전트 ----------

class AgentBase(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = ""
    system_prompt: str = ""
    model: str | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    # None 이면 API에 보내지 않음. 생성 시 필드를 생략하면 DEFAULT_REASONING_EFFORT 적용
    reasoning_effort: str | None = Field(default=None, max_length=20)
    tools: list[str] = []
    visibility: Visibility = "private"
    shared_users: list[str] = Field(default=[], description="공개 범위와 별개로 볼 수 있는 개인 (아이디)")


class AgentCreate(AgentBase):
    pass


class AgentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = None
    system_prompt: str | None = None
    model: str | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    reasoning_effort: str | None = Field(default=None, max_length=20)
    tools: list[str] | None = None
    visibility: Visibility | None = None
    shared_users: list[str] | None = None


class AgentOut(AgentBase):
    id: int
    model: str
    owner_id: int | None
    owner: str | None
    can_edit: bool
    created_at: datetime
    updated_at: datetime


# ---------- 대화 ----------

class ConversationCreate(BaseModel):
    agent_id: int
    title: str | None = None


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    agent_id: int
    title: str
    source: str | None = None
    created_at: datetime


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str | None
    tool_calls: list | None
    tool_call_id: str | None
    created_at: datetime


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)


class ToolStep(BaseModel):
    tool: str
    arguments: dict
    result: str


class ChatResponse(BaseModel):
    reply: str
    steps: list[ToolStep]
    usage: dict
    pii_masked: dict[str, int] = Field(default={}, description="마스킹된 개인정보 종류별 건수")
    blocked_tools: list[dict] = Field(default=[], description="요청자 권한이 없어 제외된 도구와 사유")


# ---------- 자동 라우팅 ----------

class RouteRequest(BaseModel):
    message: str = Field(min_length=1)
    agent_id: int | None = Field(default=None, description="지정하면 라우팅 없이 그 에이전트로 실행")
    dry_run: bool = Field(default=False, description="에이전트만 고르고 실행하지 않음")


class RoutedAgent(BaseModel):
    id: int
    name: str
    description: str


class RouteCandidate(BaseModel):
    id: int
    name: str
    blocked_tools: list[str]


class RouteResponse(BaseModel):
    routed: bool = Field(description="라우터가 골랐는지(true) / 지정 에이전트인지(false)")
    agent: RoutedAgent | None = Field(description="NULL = 적합한 에이전트 없음")
    confidence: float
    reason: str
    candidates: list[RouteCandidate]
    route_tokens: int
    conversation_id: int | None
    chat: ChatResponse | None


# ---------- 스케줄 ----------

ScheduleType = Literal["once", "interval", "daily"]
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class ScheduleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    prompt: str = Field(min_length=1)
    agent_id: int | None = Field(default=None, description="NULL = 실행할 때마다 자동 라우팅")
    schedule_type: ScheduleType
    run_at: datetime | None = Field(default=None, description="once: 실행 시각 (시간대 없으면 서버 현지 시각)")
    interval_minutes: int | None = Field(default=None, ge=1, le=10080)
    daily_time: str | None = Field(default=None, pattern=HHMM, description="daily: HH:MM (서버 현지 시각)")
    enabled: bool = True


class ScheduleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    prompt: str | None = Field(default=None, min_length=1)
    agent_id: int | None = None
    schedule_type: ScheduleType | None = None
    run_at: datetime | None = None
    interval_minutes: int | None = Field(default=None, ge=1, le=10080)
    daily_time: str | None = Field(default=None, pattern=HHMM)
    enabled: bool | None = None


class ScheduleOut(BaseModel):
    id: int
    owner: str
    is_mine: bool
    name: str
    prompt: str | None = Field(description="소유자에게만 표시")
    agent_id: int | None
    agent_name: str | None = Field(description="NULL = 자동 라우팅")
    schedule_type: str
    run_at: datetime | None
    interval_minutes: int | None
    daily_time: str | None
    rule: str
    enabled: bool
    next_run_local: str | None
    last_run_local: str | None
    last_status: str | None


class ScheduleRunOut(BaseModel):
    id: int
    trigger: str
    started_local: str
    finished_local: str | None
    status: str
    agent_id: int | None
    agent_name: str | None
    confidence: float | None
    tokens: int | None
    error: str | None
    conversation_id: int | None = Field(description="소유자에게만 표시")
    route_reason: str | None = Field(description="소유자에게만 표시")
    reply_preview: str | None = Field(description="소유자에게만 표시")


# ---------- 개인별 권한 ----------

class ToolOverrideUpdate(BaseModel):
    effect: Literal["allow", "deny"] | None = Field(description="null = 개인 설정 해제 (역할·부서 규칙 적용)")


class UserToolPermission(BaseModel):
    name: str
    description: str
    policy_scope: dict = Field(description="allowed_roles, allowed_departments, enabled")
    override: str | None = Field(description="allow | deny | null")
    can_use: bool
    denial_reason: str | None


class UserAgentAccess(BaseModel):
    id: int
    name: str
    visibility: str
    via: str = Field(description="볼 수 있는 이유")


class UserPermissions(BaseModel):
    user: UserOut
    tokens_today: int
    effective_token_limit: int
    token_limit_source: str
    tools: list[UserToolPermission]
    agents: list[UserAgentAccess]


class DirectoryEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    username: str
    display_name: str
    department: str


# ---------- 도구 · 지식 · 감사 ----------

class ToolInfo(BaseModel):
    name: str
    description: str
    parameters: dict
    risk: str
    allowed_roles: list[str] | None
    allowed_departments: list[str] | None
    enabled: bool
    can_use: bool = Field(description="현재 사용자가 이 도구를 실행할 수 있는지")
    denial_reason: str | None
    can_attach: bool = Field(description="현재 사용자가 에이전트에 이 도구를 붙일 수 있는지")


class KnowledgeDoc(BaseModel):
    id: str
    title: str
    section: str
    description: str
    classification: str
    owner: str
    version: str
    updated: str


class KnowledgeDocDetail(KnowledgeDoc):
    content: str


class KnowledgeSearchHit(BaseModel):
    id: str
    title: str
    classification: str
    score: int
    snippet: str


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    user_id: int | None
    username: str | None
    action: str
    target_type: str | None
    target_id: str | None
    outcome: str
    tokens: int | None
    detail: dict | None
    client_ip: str | None
