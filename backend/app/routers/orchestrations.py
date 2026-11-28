from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import audit
from ..db import GeneratedFile, Orchestration, RunTrace, User, get_session
from ..multi_agent import orchestrate, orchestrate_events, step_out
from ..scheduler import as_utc
from ..schemas import OrchestrateRequest, OrchestrateResponse, OrchestrationDetail, OrchestrationOut
from ..security import get_current_user
from ..streaming import stream_events

router = APIRouter(tags=["multi-agent"])


def _local(dt: datetime) -> str:
    return as_utc(dt).astimezone().strftime("%Y-%m-%d %H:%M")


def _out(o: Orchestration) -> dict:
    return {"id": o.id, "title": o.title, "source": o.source, "status": o.status, "tokens": o.tokens or 0,
            "created_local": _local(o.created_at), "updated_local": _local(o.updated_at or o.created_at)}


def _get_own(session: Session, orchestration_id: int, user: User) -> Orchestration:
    # 대화 본문 비공개 원칙: 관리자도 남의 멀티 에이전트 작업은 볼 수 없다
    o = session.get(Orchestration, orchestration_id)
    if o is None or o.user_id != user.id:
        raise HTTPException(404, f"Orchestration {orchestration_id} 를 찾을 수 없습니다")
    return o


@router.post("/orchestrate", response_model=OrchestrateResponse,
             summary="멀티 에이전트 실행: 오케스트레이터가 요청을 나눠 여러 에이전트에게 맡기고 결과를 종합",
             responses={200: {"content": {"text/event-stream": {}},
                              "description": "stream=true 면 SSE: start · step_start · step_done · delta · done · error"}})
def run(body: OrchestrateRequest, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    if body.stream:
        user_id = user.id
        return stream_events(lambda s: orchestrate_events(s, s.get(User, user_id), body.message,
                                                          orchestration_id=body.orchestration_id, stream=True))
    try:
        return orchestrate(session, user, body.message, orchestration_id=body.orchestration_id)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"멀티 에이전트 실행 실패: {type(e).__name__}: {e}")


@router.get("/orchestrations", response_model=list[OrchestrationOut], summary="내 멀티 에이전트 작업 목록 (최신순)")
def list_orchestrations(source: str | None = None, limit: int = Query(50, ge=1, le=500),
                        user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    stmt = select(Orchestration).where(Orchestration.user_id == user.id).order_by(Orchestration.id.desc()).limit(limit)
    if source:
        stmt = stmt.where(Orchestration.source == source)
    return [_out(o) for o in session.scalars(stmt)]


@router.get("/orchestrations/{orchestration_id}", response_model=OrchestrationDetail,
            summary="작업 상세: 요청별 최종 답변과 협업 과정(에이전트 위임 내역)")
def get_orchestration(orchestration_id: int, user: User = Depends(get_current_user),
                      session: Session = Depends(get_session)):
    o = _get_own(session, orchestration_id, user)
    turns: list[dict] = []
    for m in o.messages or []:
        if m["role"] == "user":
            turns.append({"turn": len(turns) + 1, "request": m["content"], "answer": None, "steps": [], "files": []})
        elif m["role"] == "assistant" and not m.get("tool_calls") and turns:
            turns[-1]["answer"] = m["content"]
    for s in o.steps:
        if 1 <= s.turn <= len(turns):
            turns[s.turn - 1]["steps"].append(step_out(s))
    traces = session.scalars(select(RunTrace).where(RunTrace.orchestration_id == o.id, RunTrace.kind == "orchestrate",
                                                    RunTrace.status == "success"))
    for t in traces:  # 요청별 최종 답변의 실행 추적 (피드백 대상)
        if t.turn and 1 <= t.turn <= len(turns):
            turns[t.turn - 1].update(run_id=t.id, rating=t.rating)
    for f in session.scalars(select(GeneratedFile).where(GeneratedFile.orchestration_id == o.id,
                                                         GeneratedFile.user_id == user.id).order_by(GeneratedFile.id)):
        if f.turn and 1 <= f.turn <= len(turns):
            turns[f.turn - 1]["files"].append({"id": f.id, "filename": f.filename, "kind": f.kind})
    return {**_out(o), "turns": turns}


@router.delete("/orchestrations/{orchestration_id}", status_code=204,
               summary="작업 삭제 (에이전트별 실행 대화는 각 에이전트 대화 목록에 남음)")
def delete_orchestration(orchestration_id: int, user: User = Depends(get_current_user),
                         session: Session = Depends(get_session)):
    session.delete(_get_own(session, orchestration_id, user))
    session.execute(delete(GeneratedFile).where(GeneratedFile.orchestration_id == orchestration_id))  # 이 작업에서 만든 파일도
    audit.record(session, user, "orchestration.delete", target_type="orchestration", target_id=orchestration_id)
