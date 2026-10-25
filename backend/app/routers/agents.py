from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import audit
from ..config import DEFAULT_REASONING_EFFORT, DEFAULT_MODEL
from ..db import Agent, User, get_session
from ..governance_store import load_tool_policies
from ..policy import can_attach_tool, can_create_agent, can_edit_agent, can_view_agent, tool_denial_reason
from ..schemas import AgentCreate, AgentOut, AgentUpdate, ToolInfo
from ..security import get_current_user
from ..tools import REGISTRY

router = APIRouter(tags=["agents"])


def agent_out(agent: Agent, user: User) -> AgentOut:
    return AgentOut(
        id=agent.id, name=agent.name, description=agent.description, system_prompt=agent.system_prompt,
        model=agent.model, temperature=agent.temperature, reasoning_effort=agent.reasoning_effort,
        tools=agent.tools, visibility=agent.visibility or "private", shared_users=agent.shared_users or [],
        owner_id=agent.owner_id,
        owner=agent.owner.username if agent.owner else None, can_edit=can_edit_agent(user, agent),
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
    for t in REGISTRY.values():
        p = policies[t.name]
        reason = tool_denial_reason(user, p)
        result.append(ToolInfo(name=t.name, description=t.description, parameters=t.parameters, risk=t.risk,
                               allowed_roles=p.allowed_roles, allowed_departments=p.allowed_departments,
                               enabled=p.enabled, can_use=reason is None, denial_reason=reason,
                               can_attach=can_attach_tool(user, p)))
    return result


@router.get("/agents", response_model=list[AgentOut], summary="에이전트 목록 (요청자가 볼 수 있는 것만)")
def list_agents(
    q: str | None = Query(None, description="이름·설명 검색어"),
    tool: str | None = Query(None, description="이 도구를 쓰는 에이전트만"),
    mine: bool = Query(False, description="내가 소유한 에이전트만"),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    agents = session.scalars(select(Agent).order_by(Agent.id)).all()
    result = []
    for a in agents:
        if not can_view_agent(user, a):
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
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, "같은 이름의 에이전트가 이미 있습니다")
    audit.record(session, user, "agent.update", target_type="agent", target_id=agent.id,
                 detail={"changed": sorted(changes)})
    return agent_out(agent, user)


@router.delete("/agents/{agent_id}", status_code=204)
def delete_agent(agent_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    agent = get_visible_agent(session, agent_id, user)
    if not can_edit_agent(user, agent):
        audit.record(session, user, "agent.delete", target_type="agent", target_id=agent.id, outcome="denied")
        raise HTTPException(403, "이 에이전트를 삭제할 권한이 없습니다 (소유자 또는 관리자만)")
    name = agent.name
    session.delete(agent)
    audit.record(session, user, "agent.delete", target_type="agent", target_id=agent_id, detail={"name": name})
