"""실행 추적 조회와 답변 피드백(👍/👎).

- 추적 본문(도구 인자·결과, 위임 작업 지시)은 실행한 본인만 본다. 관리자는 같은 추적의 메타데이터(단계·시간·토큰·상태)만 본다.
- 피드백은 본인이 자기 답변에 남긴다. 의견(comment)은 개선 목적으로 관리자에게 공개된다 (화면에 안내).
"""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import RunTrace, User, get_session, utcnow
from ..policy import SEE_ALL_ROLES, can_see_all
from ..scheduler import as_utc
from ..schemas import FeedbackIn, FeedbackOut, RunTraceOut
from ..security import get_current_user, require_roles

router = APIRouter(tags=["runs"])

PRIVATE_KEYS = ("arguments", "result_preview", "task")  # 본인에게만 보이는 추적 항목


def _local(dt: datetime | None) -> str:
    return as_utc(dt).astimezone().strftime("%Y-%m-%d %H:%M:%S") if dt else ""


def trace_out(session: Session, t: RunTrace, viewer: User) -> dict:
    mine = t.user_id == viewer.id
    events = t.events or []
    if not mine:
        events = [{k: v for k, v in e.items() if k not in PRIVATE_KEYS} for e in events]
    owner = session.get(User, t.user_id)
    return {"id": t.id, "kind": t.kind, "source": t.source, "user": owner.username if owner else None,
            "agent_id": t.agent_id, "agent_name": t.agent_name, "conversation_id": t.conversation_id if mine else None,
            "orchestration_id": t.orchestration_id if mine else None, "turn": t.turn, "model": t.model,
            "status": t.status, "started_local": _local(t.started_at), "elapsed_ms": t.elapsed_ms,
            "prompt_tokens": t.prompt_tokens or 0, "completion_tokens": t.completion_tokens or 0, "error": t.error,
            "events": events, "rating": t.rating, "feedback_comment": t.feedback_comment, "is_mine": mine}


def _get(session: Session, run_id: int, user: User, owner_only: bool = False) -> RunTrace:
    t = session.get(RunTrace, run_id)
    if t is None or not (t.user_id == user.id or (can_see_all(user) and not owner_only)):
        raise HTTPException(404, f"실행 추적 {run_id} 를 찾을 수 없습니다")
    return t


@router.get("/runs/{run_id}", response_model=RunTraceOut,
            summary="실행 추적: 모델 호출·도구 실행·승인·위임 단계별 시간과 토큰 (관리자·보안 담당자는 남의 것을 메타데이터만)")
def get_run(run_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    return trace_out(session, _get(session, run_id, user), user)


@router.get("/runs", response_model=list[RunTraceOut], summary="내 실행 추적 목록 (관리자·보안 담당자는 all=true 로 전체 메타데이터)")
def list_runs(conversation_id: int | None = None, orchestration_id: int | None = None, all: bool = Query(False),
              limit: int = Query(50, ge=1, le=500), user: User = Depends(get_current_user),
              session: Session = Depends(get_session)):
    stmt = select(RunTrace).order_by(RunTrace.id.desc()).limit(limit)
    if not (all and can_see_all(user)):
        stmt = stmt.where(RunTrace.user_id == user.id)
    if conversation_id is not None:
        stmt = stmt.where(RunTrace.conversation_id == conversation_id)
    if orchestration_id is not None:
        stmt = stmt.where(RunTrace.orchestration_id == orchestration_id)
    return [trace_out(session, t, user) for t in session.scalars(stmt)]


@router.post("/runs/{run_id}/feedback", response_model=RunTraceOut, summary="내 답변에 👍(1)/👎(-1) 와 의견. 다시 보내면 덮어씀")
def give_feedback(run_id: int, body: FeedbackIn, user: User = Depends(get_current_user),
                  session: Session = Depends(get_session)):
    t = _get(session, run_id, user, owner_only=True)
    if t.status != "success":
        raise HTTPException(409, f"답변이 끝난 실행에만 피드백할 수 있습니다 (현재 {t.status})")
    t.rating, t.feedback_comment, t.feedback_at = body.rating, (body.comment or "").strip() or None, utcnow()
    audit.record(session, user, "feedback", target_type="run", target_id=t.id,
                 detail={"rating": t.rating, "kind": t.kind, "agent_id": t.agent_id, "has_comment": bool(t.feedback_comment)})
    return trace_out(session, t, user)


@router.get("/feedback", response_model=list[FeedbackOut], summary="답변 피드백 목록 (관리자·보안 담당자). 👎 와 의견으로 개선점 찾기")
def list_feedback(rating: int | None = Query(None, description="1 또는 -1"), days: int = Query(30, ge=1, le=365),
                  agent_id: int | None = None, limit: int = Query(200, ge=1, le=1000),
                  _: User = Depends(require_roles(*SEE_ALL_ROLES)), session: Session = Depends(get_session)):
    stmt = (select(RunTrace).where(RunTrace.rating.is_not(None), RunTrace.feedback_at >= utcnow() - timedelta(days=days))
            .order_by(RunTrace.feedback_at.desc()).limit(limit))
    if rating in (1, -1):
        stmt = stmt.where(RunTrace.rating == rating)
    if agent_id is not None:
        stmt = stmt.where(RunTrace.agent_id == agent_id)
    users = {u.id: u.username for u in session.scalars(select(User))}
    return [{"run_id": t.id, "kind": t.kind, "user": users.get(t.user_id), "agent_id": t.agent_id,
             "agent_name": t.agent_name or ("멀티 에이전트" if t.kind == "orchestrate" else None), "rating": t.rating,
             "comment": t.feedback_comment, "feedback_local": _local(t.feedback_at), "status": t.status,
             "elapsed_ms": t.elapsed_ms, "tokens": (t.prompt_tokens or 0) + (t.completion_tokens or 0)}
            for t in session.scalars(stmt)]
