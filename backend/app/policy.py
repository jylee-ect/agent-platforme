"""권한 정책. 접근 판단은 모두 이 모듈의 함수로만 한다."""
import hashlib
import json
from dataclasses import dataclass, field

from .db import Agent, Conversation, User

ROLES = ("admin", "security", "builder", "user")
ROLE_LABELS = {"admin": "관리자", "security": "보안 담당자", "builder": "제작자", "user": "사용자"}
# 전체를 조회할 수 있는 역할. 관리자는 조회 + 변경, 보안 담당자는 조회만 한다 (변경·승인은 관리자)
SEE_ALL_ROLES = ("admin", "security")
VISIBILITIES = ("private", "department", "public")

# 데이터·문서 열람 권한은 이 플랫폼이 판단하지 않는다 (데이터 플랫폼이 서명 신원으로 판단)


@dataclass
class ToolPolicyView:
    """도구 1개에 실제 적용 중인 권한 (DB 값, 없으면 코드 기본값)."""

    name: str
    risk: str
    allowed_roles: list[str] | None  # None = 모든 역할
    allowed_departments: list[str] | None  # None = 모든 부서
    enabled: bool
    requires_approval: bool = False  # 실행 전 사람 승인 (채팅: 승인 대기, 사람이 없는 실행: 제외)
    user_allow: set[int] = field(default_factory=set)  # 개인별 허용 (역할·부서 규칙 무시)
    user_deny: set[int] = field(default_factory=set)  # 개인별 차단


def is_admin(user: User) -> bool:
    return user.role == "admin"


def is_security(user: User) -> bool:
    """보안 담당자: 모든 에이전트·커넥터·도구·관리 화면에 접근한다 (점검 목적). 설정 변경·승인·남의 것 수정은 하지 못한다."""
    return user.role == "security"


def can_see_all(user: User) -> bool:
    """남의 것까지 전부 조회할 수 있는가 (관리자·보안 담당자). 변경 권한은 is_admin 으로 따로 본다."""
    return user.role in SEE_ALL_ROLES


def can_create_agent(user: User) -> bool:
    return user.role in ("admin", "builder")


def can_view_agent(user: User, agent: Agent) -> bool:
    if can_see_all(user) or agent.owner_id == user.id:
        return True
    visibility = agent.visibility or "private"
    if visibility == "public" or user.username in (agent.shared_users or []):
        return True
    if visibility == "department":
        return bool(agent.owner and agent.owner.department and agent.owner.department == user.department)
    return False


def can_edit_agent(user: User, agent: Agent) -> bool:
    return is_admin(user) or agent.owner_id == user.id


def tool_denial_reason(user: User, policy: ToolPolicyView) -> str | None:
    """요청자가 이 도구를 실행할 수 없는 이유. 실행 가능하면 None.

    관리자도 예외 없이 같은 규칙을 적용한다 (부서 데이터는 그 부서만. 관리자는 정책을 바꿀 수는 있다).
    보안 담당자는 역할·부서 규칙을 적용받지 않는다 (모든 도구·커넥터 사용). 사용 중지와 개인별 차단은 보안 담당자에게도 적용된다.
    우선순위: 사용 중지 > 개인별 차단 > 개인별 허용 > 보안 담당자 > 역할·부서 규칙
    """
    if not policy.enabled:
        return "관리자가 사용을 중지한 도구"
    if user.id in policy.user_deny:
        return "개인별 차단"
    if user.id in policy.user_allow or is_security(user):
        return None
    if policy.allowed_roles and user.role not in policy.allowed_roles:
        return "허용 역할: " + ", ".join(ROLE_LABELS.get(r, r) for r in policy.allowed_roles)
    if policy.allowed_departments and user.department not in policy.allowed_departments:
        return "허용 부서: " + ", ".join(policy.allowed_departments)
    return None


def can_use_tool(user: User, policy: ToolPolicyView) -> bool:
    return tool_denial_reason(user, policy) is None


def can_attach_tool(user: User, policy: ToolPolicyView) -> bool:
    # 관리자는 관리 목적으로 어떤 도구든 붙일 수 있다 (실행 여부는 요청자마다 can_use_tool 로 따로 판단)
    # 제작자는 자기가 실행할 수 있는 도구만 붙일 수 있다
    return is_admin(user) or (can_create_agent(user) and can_use_tool(user, policy))


# ---------- MCP (에이전트를 외부 AI 클라이언트에 제공) ----------

MCP_STATUSES = ("none", "pending", "approved", "rejected")


def can_use_mcp(user: User) -> bool:
    """MCP 로 에이전트를 쓸 수 있는 사람인가 (관리자가 사람별로 켠다. 기본은 꺼짐)."""
    return bool(user.mcp_allowed)


def mcp_fingerprint(agent: Agent) -> str:
    """승인 대상 구성(붙은 도구·문서 범위)의 지문. 승인 뒤 이 값이 달라지면 재승인이 필요하다."""
    data = {"tools": sorted(agent.tools or []), "doc_collections": sorted(agent.doc_collections or [])}
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def mcp_published(agent: Agent) -> bool:
    return agent.mcp_status == "approved" and agent.mcp_approved_hash == mcp_fingerprint(agent)


def can_use_agent_via_mcp(user: User, agent: Agent, preview: bool = False) -> bool:
    """MCP 로 이 에이전트를 쓸 수 있는가: 볼 수 있고 + MCP 공개가 승인된 에이전트.

    preview(포털 플레이그라운드): 승인 전이라도 만든 사람·관리자·보안 담당자는 시험할 수 있다 (포털 안에서만 도는 호출).
    외부 AI 클라이언트로 나가는 것은 누구에게든 승인된 에이전트뿐이다.
    """
    if not can_view_agent(user, agent):
        return False
    return mcp_published(agent) or (preview and (can_edit_agent(user, agent) or is_security(user)))


def can_access_conversation(user: User, conversation: Conversation) -> bool:
    # 대화 내용은 본인만 본다. 관리자·보안 담당자도 본문 대신 감사 로그(메타데이터)로만 확인한다
    return conversation.user_id == user.id
