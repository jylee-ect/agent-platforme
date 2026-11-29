from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

Flag = Annotated[bool, BeforeValidator(bool)]  # DB 의 NULL 을 False 로 읽는다
Role = Literal["admin", "security", "builder", "user"]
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
    mcp_allowed: bool = Field(default=False, description="MCP 사용 허용 (AI 클라이언트에 커넥터 연결). 기본 꺼짐")


class LoginRequest(BaseModel):
    username: str | None = Field(default=None, description="(mock 모드) 로그인할 사용자 아이디")
    api_key: str | None = Field(default=None, description="개인 API 키")


class UserUpdate(BaseModel):
    display_name: str | None = None
    department: str | None = None
    role: Role | None = None
    clearance: Clearance | None = None
    is_active: bool | None = None
    daily_token_limit: int | None = Field(default=None, ge=0, description="null 로 보내면 전체 기본값으로 되돌림")
    mcp_allowed: bool | None = Field(default=None, description="MCP 사용 허용. 끄면 그 사람의 MCP 연결이 모두 끊긴다")


class Persona(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    username: str
    display_name: str
    department: str
    role: str
    clearance: str
    mcp_allowed: Flag = False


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
    mcp_allowed: Flag = False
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
    source: str = "builtin"
    risk: str
    allowed_roles: list[str] | None = Field(description="NULL = 모든 역할")
    allowed_departments: list[str] | None = Field(description="NULL = 모든 부서")
    enabled: bool
    requires_approval: bool = Field(description="실행 전 사람 승인 필요 (채팅: 승인 대기, 스케줄·위임·쓰기 차단 웹훅: 제외)")


class ToolPolicyUpdate(BaseModel):
    allowed_roles: list[Role] | None = None
    allowed_departments: list[str] | None = None
    enabled: bool | None = None
    requires_approval: bool | None = None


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
    doc_collections: list[str] = Field(default=[], description="검색할 데이터 플랫폼 문서 컬렉션 ID (빈 목록 = 제한 없음). "
                                                               "실행 시 문서 도구의 collections 인자로 고정됨")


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
    doc_collections: list[str] | None = None


class AgentOut(AgentBase):
    id: int
    model: str
    owner_id: int | None
    owner: str | None
    can_edit: bool
    mcp_status: str = Field(default="none", description="MCP 공개 상태: none | pending | approved | rejected")
    mcp_published: bool = Field(default=False, description="지금 MCP 로 나가는가 (승인됨 + 승인 뒤 도구·문서 범위가 바뀌지 않음)")
    mcp_requested_by: str | None = None
    mcp_decided_by: str | None = None
    mcp_decided_at: datetime | None = None
    mcp_note: str | None = None
    created_at: datetime
    updated_at: datetime


class McpDecision(BaseModel):
    note: str | None = Field(default=None, max_length=500, description="승인·반려 사유 (반려는 필수)")


class McpConnectionOut(BaseModel):
    id: str = Field(description="연결 식별자 (같은 로그인에서 나온 토큰 묶음)")
    user_id: int
    username: str | None
    client_id: str
    client_name: str | None = Field(description="클라이언트가 스스로 밝힌 이름 (확인된 값 아님)")
    connected_at: datetime | None
    expires_at: datetime = Field(description="다시 로그인해야 하는 시각")


class PlaygroundCall(BaseModel):
    tool: str
    arguments: dict = {}


class PlaygroundChat(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    history: list[dict] = Field(default=[], description="앞선 대화 [{role: user|assistant, content}]")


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
    run_id: int | None = Field(default=None, description="최종 답변이면 실행 추적 ID (피드백 대상)")
    created_at: datetime


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    stream: bool = Field(default=False, description="true = text/event-stream 으로 답변 글자·도구 실행 상황을 바로바로 보냄")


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
    run_id: int | None = Field(default=None, description="실행 추적 ID (GET /runs/{id}, 피드백)")
    status: str = Field(default="success", description="success | awaiting_approval(승인 대기 — 대화 승인 API 로 이어감)")
    pending_approvals: list[dict] = Field(default=[], description="승인을 기다리는 도구 호출")
    files: list[dict] = Field(default=[], description="이번 답변에서 만든 파일 {id, filename, kind} → GET /files/{id}")


class FileOut(BaseModel):
    id: int
    filename: str
    kind: str = Field(description="docx | xlsx")
    conversation_id: int | None
    orchestration_id: int | None
    turn: int | None
    created_local: str


# ---------- 도구 실행 승인 (사람 승인) ----------

class ApprovalDecision(BaseModel):
    decision: Literal["approve", "reject"]
    stream: bool = Field(default=False, description="모든 승인이 끝나 이어서 실행할 때 스트리밍")


class ApprovalOut(BaseModel):
    id: int
    conversation_id: int
    tool: str
    arguments: dict
    status: str = Field(description="pending | approved | rejected")
    result_preview: str | None = None


class ApprovalResult(BaseModel):
    approval: ApprovalOut
    remaining: list[ApprovalOut] = Field(description="아직 결정하지 않은 같은 대화의 승인 요청")
    chat: ChatResponse | None = Field(description="모든 승인이 끝나면 이어서 실행한 결과 (남은 승인이 있으면 null)")


# ---------- 실행 추적 · 피드백 ----------

class RunTraceOut(BaseModel):
    id: int
    kind: str = Field(description="chat | orchestrate")
    source: str | None
    user: str | None
    agent_id: int | None
    agent_name: str | None
    conversation_id: int | None
    orchestration_id: int | None
    turn: int | None
    model: str | None
    status: str
    started_local: str
    elapsed_ms: int | None
    prompt_tokens: int
    completion_tokens: int
    error: str | None
    events: list[dict] = Field(description="단계별 기록. 본인이 아니면(관리자) 도구 인자·결과·작업 지시를 뺀 메타데이터만")
    rating: int | None
    feedback_comment: str | None
    is_mine: bool


class FeedbackIn(BaseModel):
    rating: Literal[1, -1] = Field(description="1 = 👍, -1 = 👎")
    comment: str | None = Field(default=None, max_length=1000, description="관리자에게 공개됩니다 (개선 목적)")


class FeedbackOut(BaseModel):
    run_id: int
    kind: str
    user: str | None
    agent_id: int | None
    agent_name: str | None
    rating: int
    comment: str | None
    feedback_local: str
    status: str
    elapsed_ms: int | None
    tokens: int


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
    agent_id: int | None = Field(default=None, description="NULL = 실행할 때마다 멀티 에이전트가 알맞은 에이전트들을 골라 처리")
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
    agent_name: str | None = Field(description="NULL = 멀티 에이전트")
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
    orchestration_id: int | None = Field(default=None, description="멀티 에이전트 실행 ID (소유자에게만 표시)")
    route_reason: str | None = Field(description="소유자에게만 표시")
    reply_preview: str | None = Field(description="소유자에게만 표시")


# ---------- 멀티 에이전트 ----------

class OrchestrateRequest(BaseModel):
    message: str = Field(min_length=1)
    orchestration_id: int | None = Field(default=None, description="지정하면 그 작업에 이어서 요청 (이전 맥락 유지)")
    stream: bool = Field(default=False, description="true = text/event-stream 으로 위임 진행 상황·답변 글자를 바로바로 보냄")


class OrchestrationStepOut(BaseModel):
    id: int
    turn: int
    agent_id: int | None
    agent_name: str | None
    task: str
    status: str = Field(description="success | error | denied(쓸 수 없는 에이전트) | limit(한도 초과)")
    conversation_id: int | None = Field(description="이 에이전트 실행의 대화 (source=delegated)")
    run_id: int | None = Field(default=None, description="이 에이전트 실행의 추적 ID")
    reply: str | None
    tools_called: list[str]
    blocked_tools: list[str]
    tokens: int
    elapsed_ms: int
    error: str | None


class OrchestrateResponse(BaseModel):
    orchestration_id: int
    turn: int
    run_id: int | None = Field(default=None, description="오케스트레이터 실행 추적 ID (피드백 대상)")
    files: list[dict] = Field(default=[], description="이번 요청에서 만든 파일 {id, filename, kind}")
    answer: str
    steps: list[OrchestrationStepOut]
    usage: dict = Field(description="orchestrator_tokens, agent_tokens, total_tokens")
    candidates: list[RouteCandidate]
    pii_masked: dict[str, int] = {}


class OrchestrationOut(BaseModel):
    id: int
    title: str
    source: str
    status: str
    tokens: int
    created_local: str
    updated_local: str


class OrchestrationTurn(BaseModel):
    turn: int
    run_id: int | None = None
    rating: int | None = None
    files: list[dict] = []
    request: str
    answer: str | None
    steps: list[OrchestrationStepOut]


class OrchestrationDetail(OrchestrationOut):
    turns: list[OrchestrationTurn]


# ---------- 웹훅 ----------

class WebhookCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = ""
    agent_id: int | None = Field(default=None, description="NULL = 멀티 에이전트가 알맞은 에이전트들을 골라 처리")
    prompt_template: str | None = Field(default=None, description="{payload} 자리에 이벤트 데이터가 들어감 (없으면 끝에 붙임)")
    max_per_minute: int = Field(default=10, ge=1, le=600, description="분당 최대 수신 건수 (넘으면 429)")
    enabled: bool = True
    block_write_tools: bool = Field(default=True, description="승인이 필요한 도구(데이터를 바꾸는 도구) 차단. "
                                                              "false 면 승인 없이 실행 (웹훅에는 승인할 사람이 없음)")


class WebhookUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = None
    agent_id: int | None = None
    prompt_template: str | None = Field(default=None, min_length=1)
    max_per_minute: int | None = Field(default=None, ge=1, le=600)
    enabled: bool | None = None
    block_write_tools: bool | None = None


class WebhookOut(BaseModel):
    id: int
    owner: str
    is_mine: bool
    name: str
    description: str
    agent_id: int | None
    agent_name: str | None = Field(description="NULL = 멀티 에이전트")
    prompt_template: str | None = Field(description="소유자에게만 표시")
    path: str = Field(description="수신 주소 (백엔드 주소 뒤에 붙임)")
    token_hint: str = Field(description="토큰 끝 4자리")
    max_per_minute: int
    enabled: bool
    block_write_tools: bool = Field(description="true = 승인이 필요한 도구 차단")
    last_event_local: str | None
    created_local: str


class WebhookWithToken(WebhookOut):
    token: str = Field(description="X-Webhook-Token 헤더 값. 발급 시 한 번만 표시되고 서버에는 해시만 저장됩니다.")


class WebhookTestRequest(BaseModel):
    payload: dict = Field(default={}, description="보낼 이벤트 데이터")


class WebhookEventOut(BaseModel):
    id: int
    trigger: str
    received_local: str
    finished_local: str | None
    status: str = Field(description="accepted | running | success | no_agent | failed | skipped")
    payload_bytes: int
    payload_keys: list[str]
    client_ip: str | None
    agents: list[str]
    tokens: int | None
    error: str | None
    orchestration_id: int | None = Field(description="소유자에게만 표시")
    conversation_id: int | None = Field(description="소유자에게만 표시")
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


# ---------- 커넥터 ----------

ConnectorType = Literal["mcp", "openapi"]
Risk = Literal["low", "medium", "high"]
HTTP_URL = r"^https?://\S+$"


class ConnectorBase(BaseModel):
    display_name: str = Field(min_length=1, max_length=100)
    description: str = ""
    type: ConnectorType
    url: str = Field(pattern=HTTP_URL, max_length=500, description="mcp: 서버 엔드포인트 / openapi: 명세(JSON) 주소")
    base_url: str | None = Field(default=None, pattern=HTTP_URL, description="openapi: 실제 호출 주소 (없으면 명세에서)")
    auth_header: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]+$", description="예: Authorization, X-API-Token")
    auth_prefix: str | None = Field(default=None, max_length=50, description='예: "Bearer "')
    secret_env: str | None = Field(default=None, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$",
                                   description="비밀값이 든 서버 환경변수 이름 (비밀값 자체는 저장하지 않음)")
    forward_user: bool = Field(default=True, description="요청자 아이디·부서를 X-Forwarded-User/-Department 헤더로 전달")
    identity_secret_env: str | None = Field(
        default=None, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$",
        description="요청자 신원 서명 토큰(X-Platform-Identity, JWT HS256)의 비밀값이 든 환경변수 이름. "
                    "하위 시스템(데이터 플랫폼)이 이 토큰으로 요청자를 확인하고 데이터 권한을 판단")
    allow_write: bool = Field(default=False, description="openapi: GET 외 API 도 가져옴 (위험 high, 기본 관리자만)")
    default_risk: Risk = "medium"
    default_roles: list[Role] | None = Field(default=None, description="새로 발견된 도구의 기본 허용 역할 (null = 전체)")
    default_departments: list[str] | None = Field(default=None, description="새로 발견된 도구의 기본 허용 부서 (null = 전체)")
    enabled: bool = True


class ConnectorCreate(ConnectorBase):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{1,29}$", description="도구 이름 접두어 (영문 소문자 시작, 소문자·숫자·_ 2~30자)")


class ConnectorUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = None
    type: ConnectorType | None = None
    url: str | None = Field(default=None, pattern=HTTP_URL, max_length=500)
    base_url: str | None = Field(default=None, pattern=HTTP_URL)
    auth_header: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]+$")
    auth_prefix: str | None = Field(default=None, max_length=50)
    secret_env: str | None = Field(default=None, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    forward_user: bool | None = None
    identity_secret_env: str | None = Field(default=None, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    allow_write: bool | None = None
    default_risk: Risk | None = None
    default_roles: list[Role] | None = None
    default_departments: list[str] | None = None
    enabled: bool | None = None


class ConnectorTool(BaseModel):
    name: str = Field(description="플랫폼 도구 이름")
    original_name: str
    description: str
    method: str | None
    path: str | None
    read_only: bool
    registered: bool = Field(description="지금 도구로 등록되어 있는지 (커넥터 중지·미승인·검토 전이면 false)")
    review: str = Field(default="approved", description="도구 설명 검토: approved | pending(새로 생기거나 바뀜) | rejected")
    input_schema: dict | None = Field(default=None, description="입력 형식 (검토용)")


class ConnectorOut(ConnectorBase):
    id: int
    name: str
    approval_status: str = Field(description="pending(승인 대기) | approved | rejected")
    requested_by: str | None
    approved_by: str | None
    approved_local: str | None
    review_note: str | None
    tools_pending_review: int = Field(description="검토를 기다리는 도구 수")
    resolved_base_url: str | None
    secret_configured: bool | None = Field(description="secret_env 환경변수가 서버에 있는지 (secret_env 없으면 null)")
    identity_configured: bool | None = Field(description="identity_secret_env 환경변수가 서버에 있는지 (지정 안 하면 null)")
    status: str
    status_message: str | None
    last_synced_local: str | None
    tools: list[ConnectorTool]
    created_by: str | None


class ConnectorDecision(BaseModel):
    note: str | None = Field(default=None, max_length=500, description="승인·반려 사유")


class ToolReviewRequest(BaseModel):
    approve: list[str] = Field(default=[], description="승인할 도구의 원래 이름")
    reject: list[str] = Field(default=[], description="반려할 도구의 원래 이름 (등록하지 않음)")


class AllowedHosts(BaseModel):
    hosts: list[str] = Field(description="커넥터가 연결·호출할 수 있는 호스트. '*.example.com' = 하위 도메인 전체")


# ---------- 도구 · 지식 · 감사 ----------

class ToolInfo(BaseModel):
    name: str
    description: str
    parameters: dict
    risk: str
    source: str = Field(default="builtin", description="builtin 또는 커넥터 이름")
    allowed_roles: list[str] | None
    allowed_departments: list[str] | None
    enabled: bool
    requires_approval: bool = Field(default=False, description="실행 전 사람 승인 필요")
    can_use: bool = Field(description="현재 사용자가 이 도구를 실행할 수 있는지")
    denial_reason: str | None
    can_attach: bool = Field(description="현재 사용자가 에이전트에 이 도구를 붙일 수 있는지")


class DocCollection(BaseModel):
    id: str
    name: str
    description: str
    owner_department: str | None
    documents: int = Field(description="요청자가 볼 수 있는 문서 수 (데이터 플랫폼 판단)")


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
