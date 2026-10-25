"""스케줄 실행기: 백엔드 프로세스 안의 스레드가 주기적으로 실행할 스케줄을 찾아 소유자 권한으로 실행한다.

여러 워커가 동시에 돌아도 같은 실행이 중복되지 않도록, next_run_at 을 조건부 UPDATE 로 먼저 '선점'한 쪽만 실행한다.
"""
import logging
import threading
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import audit
from .config import SCHEDULER_POLL_SECONDS
from .db import Schedule, ScheduleRun, SessionLocal, utcnow
from .orchestrator import route_and_run

log = logging.getLogger("agent_platform.scheduler")


def as_utc(dt: datetime | None) -> datetime | None:
    # SQLite 는 시간대 없이 돌려준다 (저장값은 UTC)
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def compute_next_run(s: Schedule, after: datetime) -> datetime | None:
    """after 이후의 다음 실행 시각(UTC). 더 실행할 일이 없으면 None."""
    after = as_utc(after)
    if s.schedule_type == "once":
        run_at = as_utc(s.run_at)
        return run_at if run_at and s.last_run_at is None else None
    if s.schedule_type == "interval":
        return after + timedelta(minutes=s.interval_minutes)
    if s.schedule_type == "daily":
        hour, minute = map(int, s.daily_time.split(":"))
        local = after.astimezone()  # 서버 현지 시각 기준
        candidate = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= local:
            candidate += timedelta(days=1)
        return candidate.astimezone(timezone.utc)
    raise ValueError(f"알 수 없는 스케줄 유형: {s.schedule_type}")


def describe(s: Schedule) -> str:
    if s.schedule_type == "daily":
        return f"매일 {s.daily_time}"
    if s.schedule_type == "interval":
        return f"{s.interval_minutes}분마다"
    return "한 번 " + (as_utc(s.run_at).astimezone().strftime("%Y-%m-%d %H:%M") if s.run_at else "")


def run_schedule(session: Session, schedule: Schedule, trigger: str) -> ScheduleRun:
    """스케줄 1건 실행. 소유자 권한·토큰 한도·도구 권한을 실행 시점에 다시 적용한다."""
    run = ScheduleRun(schedule_id=schedule.id, trigger=trigger, status="running")
    session.add(run)
    session.commit()
    owner = schedule.owner
    try:
        if not owner.is_active:
            run.status, run.error = "skipped", "소유자 계정이 비활성화되어 실행하지 않았습니다"
        else:
            result = route_and_run(session, owner, schedule.prompt, agent_id=schedule.agent_id,
                                   source="schedule", title=f"[스케줄] {schedule.name}")
            run.route_reason, run.confidence = result["reason"], result["confidence"]
            if result["agent"] is None:
                run.status = "no_agent"
                run.tokens = result["route_tokens"]
            else:
                chat = result["chat"]
                run.status = "success"
                run.agent_id, run.agent_name = result["agent"].id, result["agent"].name
                run.conversation_id = result["conversation_id"]
                run.reply_preview = chat["reply"][:500]
                run.tokens = result["route_tokens"] + chat["usage"]["prompt_tokens"] + chat["usage"]["completion_tokens"]
    except HTTPException as e:
        run.status = "skipped" if e.status_code == 429 else "failed"
        run.error = str(e.detail)
    except Exception as e:  # 한 스케줄의 실패가 실행기 전체를 멈추지 않게 한다
        log.exception("스케줄 %s 실행 실패", schedule.id)
        run.status, run.error = "failed", f"{type(e).__name__}: {str(e)[:300]}"
    run.finished_at = utcnow()
    schedule.last_run_at, schedule.last_status = run.finished_at, run.status
    audit.record(session, owner, "schedule.run", target_type="schedule", target_id=schedule.id,
                 outcome="error" if run.status == "failed" else "success",
                 detail={"trigger": trigger, "status": run.status, "agent_id": run.agent_id, "run_id": run.id},
                 commit=False)
    session.commit()
    return run


def tick() -> int:
    """실행할 때가 된 스케줄을 실행하고 실행 건수를 돌려준다."""
    count = 0
    with SessionLocal() as session:
        now = utcnow()
        due = session.scalars(select(Schedule).where(
            Schedule.enabled.is_(True), Schedule.next_run_at.is_not(None), Schedule.next_run_at <= now)).all()
        for s in due:
            old = s.next_run_at
            nxt = compute_next_run(s, now) if s.schedule_type != "once" else None
            claimed = session.execute(
                update(Schedule).where(Schedule.id == s.id, Schedule.next_run_at == old)
                .values(next_run_at=nxt, enabled=s.schedule_type != "once")
            ).rowcount
            session.commit()
            if claimed != 1:
                continue  # 다른 워커가 먼저 가져감
            session.refresh(s)
            run_schedule(session, s, "scheduler")
            count += 1
    return count


class SchedulerThread:
    def __init__(self):
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="agent-scheduler", daemon=True)

    def start(self):
        self._thread.start()
        log.info("스케줄 실행기 시작 (%s초 주기)", SCHEDULER_POLL_SECONDS)

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=5)

    def _loop(self):
        while not self._stop.wait(SCHEDULER_POLL_SECONDS):
            try:
                tick()
            except Exception:
                log.exception("스케줄 확인 중 오류")
