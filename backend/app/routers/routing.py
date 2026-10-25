from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import User, get_session
from ..orchestrator import route_and_run
from ..schemas import RouteRequest, RouteResponse, RoutedAgent
from ..security import get_current_user

router = APIRouter(tags=["routing"])


@router.post("/route", response_model=RouteResponse,
             summary="요청에 알맞은 에이전트를 골라 새 대화에서 실행 (요청자가 쓸 수 있는 에이전트·도구만 후보)")
def route(body: RouteRequest, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    try:
        r = route_and_run(session, user, body.message, agent_id=body.agent_id, dry_run=body.dry_run)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"라우팅·실행 실패: {type(e).__name__}: {e}")
    agent = r["agent"]
    return RouteResponse(
        routed=r["routed"], confidence=r["confidence"], reason=r["reason"], candidates=r["candidates"],
        route_tokens=r["route_tokens"], conversation_id=r["conversation_id"], chat=r["chat"],
        agent=RoutedAgent(id=agent.id, name=agent.name, description=agent.description) if agent else None,
    )
