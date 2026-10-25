"""권한 정책. 접근 판단은 모두 이 모듈의 함수로만 한다."""
from dataclasses import dataclass, field

from .db import Agent, Conversation, User

ROLES = ("admin", "builder", "user")
ROLE_LABELS = {"admin": "관리자", "builder": "제작자", "user": "사용자"}
VISIBILITIES = ("private", "department", "public")

# 문서·데이터 열람 등급. 사용자 clearance 이하 등급만 열람 가능
CLEARANCE_LEVELS = {"public": 0, "internal": 1, "confidential": 2}
CLEARANCE_LABELS = {"public": "공개", "internal": "사내", "confidential": "대외비"}


@dataclass
class ToolPolicyView:
    """도구 1개에 실제 적용 중인 권한 (DB 값, 없으면 코드 기본값)."""

    name: str
    risk: str
    allowed_roles: list[str] | None  # None = 모든 역할
    allowed_departments: list[str] | None  # None = 모든 부서
    enabled: bool
    user_allow: set[int] = field(default_factory=set)  # 개인별 허용 (역할·부서 규칙 무시)
    user_deny: set[int] = field(default_factory=set)  # 개인별 차단


def is_admin(user: User) -> bool:
    return user.role == "admin"


def can_create_agent(user: User) -> bool:
    return user.role in ("admin", "builder")


def can_view_agent(user: User, agent: Agent) -> bool:
    if is_admin(user) or agent.owner_id == user.id:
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
    우선순위: 사용 중지 > 개인별 차단 > 개인별 허용 > 역할·부서 규칙
    """
    if not policy.enabled:
        return "관리자가 사용을 중지한 도구"
    if user.id in policy.user_deny:
        return "개인별 차단"
    if user.id in policy.user_allow:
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


def can_read_classification(user: User, classification: str) -> bool:
    # 등급을 알 수 없으면 가장 높은 등급으로 취급한다 (fail-closed)
    required = CLEARANCE_LEVELS.get(classification, CLEARANCE_LEVELS["confidential"])
    return CLEARANCE_LEVELS.get(user.clearance, 0) >= required


def can_access_conversation(user: User, conversation: Conversation) -> bool:
    # 대화 내용은 본인만 본다. 관리자도 본문 대신 감사 로그(메타데이터)로만 확인한다
    return conversation.user_id == user.id
