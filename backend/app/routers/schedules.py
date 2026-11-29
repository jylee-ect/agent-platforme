from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import Agent, Schedule, User, get_session, utcnow
from ..policy import can_see_all, can_view_agent, is_admin
from ..scheduler import as_utc, compute_next_run, describe, run_schedule
from ..schemas import ScheduleCreate, ScheduleOut, ScheduleRunOut, ScheduleUpdate
from ..security import get_current_user

router = APIRouter(tags=["schedules"])


def _local(dt: datetime | None) -> str | None:
    return as_utc(dt).astimezone().strftime("%Y-%m-%d %H:%M") if dt else None


def _to_utc(dt: datetime | None) -> datetime | None:
    # 시간대가 없으면 서버 현지 시각으로 본다
    return None if dt is None else (dt.astimezone() if dt.tzinfo is None else dt).astimezone(timezone.utc)


def _out(session: Session, s: Schedule, user: User) -> ScheduleOut:
    mine = s.owner_id == user.id
    agent = session.get(Agent, s.agent_id) if s.agent_id else None
    return ScheduleOut(
        id=s.id, owner=s.owner.username, is_mine=mine, name=s.name, prompt=s.prompt if mine else None,
        agent_id=s.agent_id, agent_name=(agent.name if agent else "(삭제된 에이전트)") if s.agent_id else None,
        schedule_type=s.schedule_type, run_at=s.run_at, interval_minutes=s.interval_minutes, daily_time=s.daily_time,
        rule=describe(s), enabled=s.enabled, next_run_local=_local(s.next_run_at) if s.enabled else None,
        last_run_local=_local(s.last_run_at), last_status=s.last_status,
    )


def _validate(session: Session, owner: User, s: Schedule) -> None:
    if s.schedule_type == "once" and not s.run_at:
        raise HTTPException(422, "한 번 실행(once)은 run_at 이 필요합니다")
    if s.schedule_type == "interval" and not s.interval_minutes:
        raise HTTPException(422, "주기 실행(interval)은 interval_minutes 가 필요합니다")
    if s.schedule_type == "daily" and not s.daily_time:
        raise HTTPException(422, "매일 실행(daily)은 daily_time(HH:MM)이 필요합니다")
    if s.agent_id is not None:
        agent = session.get(Agent, s.agent_id)
        if agent is None or not can_view_agent(owner, agent):
            raise HTTPException(404, f"Agent {s.agent_id} 를 찾을 수 없습니다")


def _get(session: Session, schedule_id: int, user: User, owner_only: bool = False, read: bool = False) -> Schedule:
    """read=True(조회)는 보안 담당자도 남의 것을 볼 수 있다. 수정·삭제는 소유자와 관리자만."""
    s = session.get(Schedule, schedule_id)
    if s is None or not (s.owner_id == user.id or (is_admin(user) and not owner_only) or (read and can_see_all(user))):
        raise HTTPException(404, f"Schedule {schedule_id} 를 찾을 수 없습니다")
    return s


@router.get("/schedules", response_model=list[ScheduleOut], summary="내 스케줄 (관리자·보안 담당자는 all=true 로 전체)")
def list_schedules(all: bool = Query(False), user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    stmt = select(Schedule).order_by(Schedule.id.desc())
    if not (all and can_see_all(user)):
        stmt = stmt.where(Schedule.owner_id == user.id)
    return [_out(session, s, user) for s in session.scalars(stmt)]


@router.post("/schedules", response_model=ScheduleOut, status_code=201)
def create_schedule(body: ScheduleCreate, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    s = Schedule(owner_id=user.id, **body.model_dump(exclude={"run_at"}), run_at=_to_utc(body.run_at))
    _validate(session, user, s)
    s.next_run_at = compute_next_run(s, utcnow()) if s.enabled else None
    session.add(s)
    session.flush()
    audit.record(session, user, "schedule.create", target_type="schedule", target_id=s.id,
                 detail={"name": s.name, "rule": describe(s), "agent_id": s.agent_id})
    return _out(session, s, user)


@router.patch("/schedules/{schedule_id}", response_model=ScheduleOut,
              summary="수정 (소유자). 관리자는 남의 스케줄을 사용/중지(enabled)만 바꿀 수 있음")
def update_schedule(schedule_id: int, body: ScheduleUpdate, user: User = Depends(get_current_user),
                    session: Session = Depends(get_session)):
    s = _get(session, schedule_id, user)
    changes = body.model_dump(exclude_unset=True)
    if s.owner_id != user.id and set(changes) - {"enabled"}:
        raise HTTPException(403, "다른 사람의 스케줄은 사용/중지만 바꿀 수 있습니다 (내용 수정은 소유자만)")
    if "run_at" in changes:
        changes["run_at"] = _to_utc(changes["run_at"])
    for key, value in changes.items():
        setattr(s, key, value)
    if {"schedule_type", "run_at", "interval_minutes", "daily_time"} & set(changes):
        s.last_run_at = None if s.schedule_type == "once" else s.last_run_at
    _validate(session, s.owner, s)
    s.next_run_at = compute_next_run(s, utcnow()) if s.enabled else None
    audit.record(session, user, "schedule.update", target_type="schedule", target_id=s.id,
                 detail={"changed": sorted(changes), "owner": s.owner.username})
    return _out(session, s, user)


@router.delete("/schedules/{schedule_id}", status_code=204)
def delete_schedule(schedule_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    s = _get(session, schedule_id, user)
    owner = s.owner.username
    session.delete(s)
    audit.record(session, user, "schedule.delete", target_type="schedule", target_id=schedule_id, detail={"owner": owner})


@router.post("/schedules/{schedule_id}/run", response_model=ScheduleRunOut, summary="지금 실행 (소유자만, 소유자 권한으로)")
def run_now(schedule_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    s = _get(session, schedule_id, user, owner_only=True)
    return _run_out(run_schedule(session, s, "manual"), True)


@router.get("/schedules/{schedule_id}/runs", response_model=list[ScheduleRunOut])
def list_runs(schedule_id: int, limit: int = Query(20, ge=1, le=200), user: User = Depends(get_current_user),
              session: Session = Depends(get_session)):
    s = _get(session, schedule_id, user, read=True)
    return [_run_out(r, s.owner_id == user.id) for r in s.runs[:limit]]


def _run_out(r, mine: bool) -> ScheduleRunOut:
    # 관리자도 남의 실행 결과 본문·라우팅 사유는 볼 수 없다 (대화 본문 비공개 원칙)
    return ScheduleRunOut(
        id=r.id, trigger=r.trigger, started_local=_local(r.started_at), finished_local=_local(r.finished_at),
        status=r.status, agent_id=r.agent_id, agent_name=r.agent_name, confidence=r.confidence, tokens=r.tokens,
        error=r.error, conversation_id=r.conversation_id if mine else None,
        orchestration_id=r.orchestration_id if mine else None,
        route_reason=r.route_reason if mine else None, reply_preview=r.reply_preview if mine else None,
    )
