import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import audit, connectors
from ..config import DEFAULT_MODEL, DEFAULT_REASONING_EFFORT, DOCS_CONNECTOR
from ..db import Agent, Connector, Conversation, GeneratedFile, User, get_session, utcnow
from ..governance_store import load_tool_policies
from ..policy import (can_attach_tool, can_create_agent, can_edit_agent, can_view_agent, is_admin, mcp_fingerprint,
                      mcp_published, tool_denial_reason)
from ..schemas import AgentCreate, AgentOut, AgentUpdate, DocCollection, McpDecision, ToolInfo
from ..security import get_current_user, require_roles
from ..tools import REGISTRY

router = APIRouter(tags=["agents"])


def agent_out(agent: Agent, user: User) -> AgentOut:
    return AgentOut(
        id=agent.id, name=agent.name, description=agent.description, system_prompt=agent.system_prompt,
        model=agent.model, temperature=agent.temperature, reasoning_effort=agent.reasoning_effort,
        tools=agent.tools, visibility=agent.visibility or "private", shared_users=agent.shared_users or [],
        doc_collections=agent.doc_collections or [], owner_id=agent.owner_id,
        owner=agent.owner.username if agent.owner else None, can_edit=can_edit_agent(user, agent),
        mcp_status=agent.mcp_status or "none", mcp_published=mcp_published(agent),
        mcp_requested_by=agent.mcp_requested_by, mcp_decided_by=agent.mcp_decided_by,
        mcp_decided_at=agent.mcp_decided_at, mcp_note=agent.mcp_note,
        created_at=agent.created_at, updated_at=agent.updated_at,
    )


def get_visible_agent(session: Session, agent_id: int, user: User) -> Agent:
    agent = session.get(Agent, agent_id)
    # 볼 수 없는 에이전트는 존재 여부도 노출하지 않도록 404 로 응답한다
    if agent is None or not can_view_agent(user, agent):
        raise HTTPException(404, f"Agent {agent_id} 를 찾을 수 없습니다")
    return agent


def check_tools(session: Session, user: User, names: list[str], already: list[str] = ()) -> None:
    unknown = [n for n in names if n not in REGISTRY]
    if unknown:
        raise HTTPException(400, f"등록되지 않은 도구: {', '.join(unknown)}")
    # 이미 붙어 있던 도구는 그대로 둘 수 있고, 새로 붙이는 도구만 권한을 검사한다
    policies = load_tool_policies(session)
    denied = {n: tool_denial_reason(user, policies[n]) for n in names
              if n not in already and not can_attach_tool(user, policies[n])}
    if denied:
        audit.record(session, user, "agent.tool_denied", outcome="denied", detail={"tools": denied})
        raise HTTPException(403, "이 도구를 붙일 권한이 없습니다 (본인이 사용할 수 있는 도구만 부착 가능): "
                            + "; ".join(f"{n} — {r}" for n, r in denied.items()))


def check_shared_users(session: Session, usernames: list[str]) -> None:
    known = set(session.scalars(select(User.username).where(User.username.in_(usernames))))
    unknown = [u for u in usernames if u not in known]
    if unknown:
        raise HTTPException(400, f"등록되지 않은 사용자: {', '.join(unknown)}")


@router.get("/tools", response_model=list[ToolInfo], summary="도구 목록과 내 사용 권한")
def list_tools(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    policies = load_tool_policies(session)
    result = []
    for t in list(REGISTRY.values()):
        if t.name not in policies:
            continue  # 방금 등록된 커넥터 도구 (다음 요청부터 표시)
        p = policies[t.name]
        reason = tool_denial_reason(user, p)
        result.append(ToolInfo(name=t.name, description=t.description, parameters=t.parameters, risk=t.risk, source=t.source,
                               allowed_roles=p.allowed_roles, allowed_departments=p.allowed_departments,
                               enabled=p.enabled, requires_approval=p.requires_approval,
                               can_use=reason is None, denial_reason=reason,
                               can_attach=can_attach_tool(user, p)))
    return result


@router.get("/doc-collections", response_model=list[DocCollection],
            summary="데이터 플랫폼 문서 컬렉션 목록 (에이전트 문서 범위 선택용, 요청자 신원으로 조회 — 플랫폼은 저장하지 않음)")
def doc_collections(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    c = session.scalar(select(Connector).where(Connector.name == DOCS_CONNECTOR))
    base = (c.tools_cache or {}).get("base_url") if c and isinstance(c.tools_cache, dict) else None
    if c is None or not c.enabled or not base:
        raise HTTPException(503, f"문서 커넥터({DOCS_CONNECTOR})가 없거나 중지되어 있습니다")
    try:
        resp = httpx.get(base.rstrip("/") + "/collections", headers=connectors.build_headers(c, user), timeout=10)
    except Exception as e:
        raise HTTPException(502, f"데이터 플랫폼 연결 실패: {type(e).__name__}")
    if not resp.is_success:
        detail = resp.json().get("detail") if resp.headers.get("content-type", "").startswith("application/json") else resp.text
        raise HTTPException(resp.status_code if resp.status_code in (401, 403) else 502, f"데이터 플랫폼: {detail}")
    return resp.json()["collections"]


@router.get("/agents", response_model=list[AgentOut], summary="에이전트 목록 (요청자가 볼 수 있는 것만)")
def list_agents(
    q: str | None = Query(None, description="이름·설명 검색어"),
    tool: str | None = Query(None, description="이 도구를 쓰는 에이전트만"),
    mine: bool = Query(False, description="내가 소유한 에이전트만"),
    mcp_status: str | None = Query(None, description="MCP 공개 상태로 거르기 (none | pending | approved | rejected)"),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    agents = session.scalars(select(Agent).order_by(Agent.id)).all()
    result = []
    for a in agents:
        if not can_view_agent(user, a):
            continue
        if mcp_status and (a.mcp_status or "none") != mcp_status:
            continue
        if mine and a.owner_id != user.id:
            continue
        if tool and tool not in a.tools:
            continue
        if q and q.lower() not in f"{a.name} {a.description}".lower():
            continue
        result.append(agent_out(a, user))
    return result


@router.post("/agents", response_model=AgentOut, status_code=201)
def create_agent(body: AgentCreate, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    if not can_create_agent(user):
        audit.record(session, user, "agent.create", outcome="denied", detail={"name": body.name})
        raise HTTPException(403, "에이전트를 만들 권한이 없습니다 (builder 이상 필요)")
    check_tools(session, user, body.tools)
    check_shared_users(session, body.shared_users)
    agent = Agent(
        **body.model_dump(exclude={"model", "reasoning_effort"}),
        model=body.model or DEFAULT_MODEL,
        reasoning_effort=body.reasoning_effort if "reasoning_effort" in body.model_fields_set else DEFAULT_REASONING_EFFORT,
        owner_id=user.id,
    )
    session.add(agent)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, f"같은 이름의 에이전트가 이미 있습니다: {body.name}")
    audit.record(session, user, "agent.create", target_type="agent", target_id=agent.id,
                 detail={"name": agent.name, "tools": agent.tools, "visibility": agent.visibility,
                         "shared_users": agent.shared_users})
    return agent_out(agent, user)


@router.get("/agents/{agent_id}", response_model=AgentOut)
def get_agent(agent_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    return agent_out(get_visible_agent(session, agent_id, user), user)


@router.patch("/agents/{agent_id}", response_model=AgentOut)
def update_agent(agent_id: int, body: AgentUpdate, user: User = Depends(get_current_user),
                 session: Session = Depends(get_session)):
    agent = get_visible_agent(session, agent_id, user)
    if not can_edit_agent(user, agent):
        audit.record(session, user, "agent.update", target_type="agent", target_id=agent.id, outcome="denied")
        raise HTTPException(403, "이 에이전트를 수정할 권한이 없습니다 (소유자 또는 관리자만)")
    changes = body.model_dump(exclude_unset=True)
    if "tools" in changes:
        check_tools(session, user, changes["tools"], already=agent.tools)
    if changes.get("shared_users"):
        check_shared_users(session, changes["shared_users"])
    for key, value in changes.items():
        setattr(agent, key, value)
    # MCP 공개가 승인된 뒤 도구·문서 범위가 바뀌면 다시 승인받는다 (그동안 MCP 에서는 보이지 않음)
    reapproval = agent.mcp_status == "approved" and agent.mcp_approved_hash != mcp_fingerprint(agent)
    if reapproval:
        agent.mcp_status, agent.mcp_requested_by = "pending", user.username
        agent.mcp_decided_by = agent.mcp_decided_at = None
        agent.mcp_note = "도구·문서 범위가 바뀌어 다시 승인이 필요합니다"
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, "같은 이름의 에이전트가 이미 있습니다")
    audit.record(session, user, "agent.update", target_type="agent", target_id=agent.id,
                 detail={"changed": sorted(changes), **({"mcp_reapproval_required": True} if reapproval else {})})
    return agent_out(agent, user)


# ---------- MCP 공개: 제작자·관리자가 요청 → 요청자가 아닌 관리자가 승인 ----------

def _mcp_audit(session: Session, user: User, action: str, agent: Agent, outcome: str = "success", **detail) -> None:
    audit.record(session, user, action, target_type="agent", target_id=agent.id, outcome=outcome,
                 detail={"name": agent.name, "tools": agent.tools, "doc_collections": agent.doc_collections or [], **detail})


@router.post("/agents/{agent_id}/mcp/request", response_model=AgentOut,
             summary="MCP 공개 요청 (소유자·관리자). 요청자가 아닌 관리자가 승인해야 MCP 로 나간다")
def request_mcp(agent_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    agent = get_visible_agent(session, agent_id, user)
    if not can_edit_agent(user, agent):
        _mcp_audit(session, user, "agent.mcp_request", agent, outcome="denied")
        raise HTTPException(403, "이 에이전트의 MCP 공개를 요청할 권한이 없습니다 (소유자 또는 관리자만)")
    if agent.mcp_status == "pending":
        raise HTTPException(409, "이미 승인을 기다리고 있습니다")
    if mcp_published(agent):
        raise HTTPException(409, "이미 MCP 로 공개된 에이전트입니다")
    agent.mcp_status, agent.mcp_requested_by = "pending", user.username
    agent.mcp_decided_by = agent.mcp_decided_at = agent.mcp_note = agent.mcp_approved_hash = None
    _mcp_audit(session, user, "agent.mcp_request", agent)
    return agent_out(agent, user)


def _pending_agent(session: Session, agent_id: int, admin: User) -> Agent:
    agent = get_visible_agent(session, agent_id, admin)
    if agent.mcp_status != "pending":
        raise HTTPException(409, "승인을 기다리는 요청이 없습니다")
    return agent


@router.post("/agents/{agent_id}/mcp/approve", response_model=AgentOut, summary="MCP 공개 승인 (관리자, 요청자 본인 제외)")
def approve_mcp(agent_id: int, body: McpDecision | None = None, admin: User = Depends(require_roles("admin")),
                session: Session = Depends(get_session)):
    agent = _pending_agent(session, agent_id, admin)
    if agent.mcp_requested_by == admin.username:
        _mcp_audit(session, admin, "agent.mcp_approve", agent, outcome="denied", reason="self_approval")
        raise HTTPException(403, "자기가 요청한 MCP 공개는 승인할 수 없습니다 (다른 관리자가 승인)")
    agent.mcp_status, agent.mcp_decided_by, agent.mcp_decided_at = "approved", admin.username, utcnow()
    agent.mcp_note, agent.mcp_approved_hash = (body.note if body else None), mcp_fingerprint(agent)
    _mcp_audit(session, admin, "agent.mcp_approve", agent, requested_by=agent.mcp_requested_by)
    return agent_out(agent, admin)


@router.post("/agents/{agent_id}/mcp/reject", response_model=AgentOut, summary="MCP 공개 반려 (관리자, 사유 필수)")
def reject_mcp(agent_id: int, body: McpDecision, admin: User = Depends(require_roles("admin")),
               session: Session = Depends(get_session)):
    agent = _pending_agent(session, agent_id, admin)
    if not (body.note or "").strip():
        raise HTTPException(422, "반려 사유를 적어 주세요")
    agent.mcp_status, agent.mcp_decided_by, agent.mcp_decided_at = "rejected", admin.username, utcnow()
    agent.mcp_note, agent.mcp_approved_hash = body.note.strip(), None
    _mcp_audit(session, admin, "agent.mcp_reject", agent, requested_by=agent.mcp_requested_by)
    return agent_out(agent, admin)


@router.post("/agents/{agent_id}/mcp/unpublish", response_model=AgentOut,
             summary="MCP 공개 끄기·요청 취소 (소유자·관리자). 승인 없이 바로 적용")
def unpublish_mcp(agent_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    agent = get_visible_agent(session, agent_id, user)
    if not can_edit_agent(user, agent):
        _mcp_audit(session, user, "agent.mcp_unpublish", agent, outcome="denied")
        raise HTTPException(403, "이 에이전트의 MCP 공개를 끌 권한이 없습니다 (소유자 또는 관리자만)")
    before = agent.mcp_status or "none"
    agent.mcp_status = "none"
    agent.mcp_requested_by = agent.mcp_decided_by = agent.mcp_decided_at = agent.mcp_note = agent.mcp_approved_hash = None
    _mcp_audit(session, user, "agent.mcp_unpublish", agent, before=before, by_admin=is_admin(user) and agent.owner_id != user.id)
    return agent_out(agent, user)


@router.delete("/agents/{agent_id}", status_code=204)
def delete_agent(agent_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    agent = get_visible_agent(session, agent_id, user)
    if not can_edit_agent(user, agent):
        audit.record(session, user, "agent.delete", target_type="agent", target_id=agent.id, outcome="denied")
        raise HTTPException(403, "이 에이전트를 삭제할 권한이 없습니다 (소유자 또는 관리자만)")
    name = agent.name
    # 에이전트를 지우면 대화도 함께 지워지므로, 그 대화에서 만든 파일 기록도 지운다
    session.execute(delete(GeneratedFile).where(GeneratedFile.conversation_id.in_(
        select(Conversation.id).where(Conversation.agent_id == agent.id))))
    session.delete(agent)
    audit.record(session, user, "agent.delete", target_type="agent", target_id=agent_id, detail={"name": name})
