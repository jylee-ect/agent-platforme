import hmac
import json
from datetime import datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import audit
from ..config import WEBHOOK_MAX_BYTES
from ..context import client_ip
from ..db import Agent, User, Webhook, WebhookEvent, get_session, utcnow
from ..policy import can_see_all, can_view_agent, is_admin
from ..scheduler import as_utc
from ..schemas import (WebhookCreate, WebhookEventOut, WebhookOut, WebhookTestRequest, WebhookUpdate,
                       WebhookWithToken)
from ..security import get_current_user, require_roles
from ..webhooks import (DEFAULT_TEMPLATE, hash_token, new_token, parse_payload, payload_keys, run_event,
                        run_event_background)

router = APIRouter(tags=["webhooks"])
# 외부에서 들어오는 입구를 만드는 일이라 제작자·관리자만 만든다 (실행은 만든 사람 권한)
builders = require_roles("admin", "builder")


def _local(dt: datetime | None) -> str | None:
    return as_utc(dt).astimezone().strftime("%Y-%m-%d %H:%M:%S") if dt else None


def _out(session: Session, h: Webhook, user: User) -> dict:
    mine = h.owner_id == user.id
    agent = session.get(Agent, h.agent_id) if h.agent_id else None
    return {"id": h.id, "owner": h.owner.username, "is_mine": mine, "name": h.name, "description": h.description,
            "agent_id": h.agent_id,
            "agent_name": (agent.name if agent else "(삭제된 에이전트)") if h.agent_id else None,
            "prompt_template": h.prompt_template if mine else None, "path": f"/hooks/{h.id}",
            "token_hint": h.token_hint, "max_per_minute": h.max_per_minute, "enabled": h.enabled,
            "block_write_tools": h.block_write_tools is not False, "last_event_local": _local(h.last_event_at), "created_local": _local(h.created_at)}


def _event_out(e: WebhookEvent, mine: bool) -> dict:
    # 관리자도 남의 실행 결과 본문은 볼 수 없다 (대화 본문 비공개 원칙)
    return {"id": e.id, "trigger": e.trigger, "received_local": _local(e.received_at),
            "finished_local": _local(e.finished_at), "status": e.status, "payload_bytes": e.payload_bytes,
            "payload_keys": e.payload_keys or [], "client_ip": e.client_ip, "agents": e.agents or [],
            "tokens": e.tokens, "error": e.error, "orchestration_id": e.orchestration_id if mine else None,
            "conversation_id": e.conversation_id if mine else None, "reply_preview": e.reply_preview if mine else None}


def _check_agent(session: Session, owner: User, agent_id: int | None) -> None:
    if agent_id is not None:
        agent = session.get(Agent, agent_id)
        if agent is None or not can_view_agent(owner, agent):
            raise HTTPException(404, f"Agent {agent_id} 를 찾을 수 없습니다")


def _get(session: Session, webhook_id: int, user: User, owner_only: bool = False, read: bool = False) -> Webhook:
    """read=True(조회)는 보안 담당자도 남의 것을 볼 수 있다. 수정·삭제는 소유자와 관리자만."""
    h = session.get(Webhook, webhook_id)
    if h is None or not (h.owner_id == user.id or (is_admin(user) and not owner_only) or (read and can_see_all(user))):
        raise HTTPException(404, f"Webhook {webhook_id} 를 찾을 수 없습니다")
    return h


def _new_event(session: Session, h: Webhook, payload: object, size: int, trigger: str) -> WebhookEvent:
    event = WebhookEvent(webhook_id=h.id, trigger=trigger, payload_bytes=size, payload_keys=payload_keys(payload),
                         client_ip=client_ip.get())
    session.add(event)
    h.last_event_at = utcnow()
    session.flush()
    audit.record(session, h.owner, "webhook.receive", target_type="webhook", target_id=h.id,
                 detail={"event_id": event.id, "trigger": trigger, "payload_bytes": size,
                         "payload_keys": event.payload_keys})
    return event


# ---------- 수신 (외부 시스템 → 플랫폼) ----------

@router.post("/hooks/{webhook_id}", tags=["webhooks-inbound"],
             summary="이벤트 수신. 사용자 로그인 대신 X-Webhook-Token 으로 인증. 기본은 바로 202 응답 후 실행, wait=true 면 결과까지 대기",
             responses={202: {"description": "접수 (event_id 로 결과 조회)"}, 401: {}, 403: {}, 413: {}, 429: {}})
async def receive(webhook_id: int, request: Request, background: BackgroundTasks,
                  wait: bool = Query(False, description="true = 실행이 끝날 때까지 기다렸다가 결과 반환"),
                  x_webhook_token: str | None = Header(None), session: Session = Depends(get_session)):
    raw = await request.body()
    h = session.get(Webhook, webhook_id)
    # 없는 웹훅과 틀린 토큰을 구분하지 않는다 (웹훅 번호 탐색 방지)
    if h is None or not x_webhook_token or not hmac.compare_digest(h.token_hash, hash_token(x_webhook_token)):
        audit.record(session, None, "webhook.rejected", target_type="webhook", target_id=webhook_id, outcome="denied",
                     detail={"reason": "invalid_token"})
        raise HTTPException(401, "유효하지 않은 웹훅 주소 또는 토큰입니다")

    def reject(status: int, reason: str, message: str):
        audit.record(session, h.owner, "webhook.rejected", target_type="webhook", target_id=h.id, outcome="denied",
                     detail={"reason": reason, "payload_bytes": len(raw)})
        raise HTTPException(status, message)

    if not h.enabled:
        reject(403, "disabled", "중지된 웹훅입니다")
    if not h.owner.is_active:
        reject(403, "owner_inactive", "웹훅 소유자 계정이 비활성화되었습니다")
    if len(raw) > WEBHOOK_MAX_BYTES:
        reject(413, "payload_too_large", f"이벤트 본문이 너무 큽니다 (최대 {WEBHOOK_MAX_BYTES:,}바이트)")
    recent = session.scalar(select(func.count()).select_from(WebhookEvent).where(
        WebhookEvent.webhook_id == h.id, WebhookEvent.received_at >= utcnow() - timedelta(minutes=1)))
    if recent >= h.max_per_minute:
        reject(429, "rate_limited", f"분당 수신 한도({h.max_per_minute}건)를 넘었습니다")

    payload = parse_payload(raw)
    event = _new_event(session, h, payload, len(raw), "external")
    if wait:
        # 실행은 스레드 풀에서 (이벤트 루프를 막지 않게)
        event = await run_in_threadpool(run_event, session, h, event, payload)
        return _event_out(event, True)
    background.add_task(run_event_background, h.id, event.id, payload)
    return JSONResponse({"event_id": event.id, "status": "accepted"}, status_code=202)


# ---------- 관리 (소유자 · 관리자) ----------

@router.get("/webhooks", response_model=list[WebhookOut], summary="내 웹훅 (관리자·보안 담당자는 all=true 로 전체)")
def list_webhooks(all: bool = Query(False), user: User = Depends(get_current_user),
                  session: Session = Depends(get_session)):
    stmt = select(Webhook).order_by(Webhook.id.desc())
    if not (all and can_see_all(user)):
        stmt = stmt.where(Webhook.owner_id == user.id)
    return [_out(session, h, user) for h in session.scalars(stmt)]


@router.post("/webhooks", response_model=WebhookWithToken, status_code=201,
             summary="웹훅 생성 (제작자·관리자). 토큰은 응답에서 한 번만 표시")
def create_webhook(body: WebhookCreate, user: User = Depends(builders), session: Session = Depends(get_session)):
    _check_agent(session, user, body.agent_id)
    token = new_token()
    h = Webhook(owner_id=user.id, name=body.name, description=body.description, agent_id=body.agent_id,
                prompt_template=body.prompt_template or DEFAULT_TEMPLATE, max_per_minute=body.max_per_minute,
                enabled=body.enabled, block_write_tools=body.block_write_tools, token_hash=hash_token(token),
                token_hint=token[-4:])
    session.add(h)
    session.flush()
    session.refresh(h)
    audit.record(session, user, "webhook.create", target_type="webhook", target_id=h.id,
                 detail={"name": h.name, "agent_id": h.agent_id, "max_per_minute": h.max_per_minute,
                         "block_write_tools": h.block_write_tools})
    return {**_out(session, h, user), "token": token}


@router.get("/webhooks/{webhook_id}", response_model=WebhookOut)
def get_webhook(webhook_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    return _out(session, _get(session, webhook_id, user, read=True), user)


@router.patch("/webhooks/{webhook_id}", response_model=WebhookOut,
              summary="수정 (소유자). 관리자는 남의 웹훅을 사용/중지(enabled)만 바꿀 수 있음")
def update_webhook(webhook_id: int, body: WebhookUpdate, user: User = Depends(get_current_user),
                   session: Session = Depends(get_session)):
    h = _get(session, webhook_id, user)
    changes = body.model_dump(exclude_unset=True)
    if h.owner_id != user.id and set(changes) - {"enabled"}:
        raise HTTPException(403, "다른 사람의 웹훅은 사용/중지만 바꿀 수 있습니다 (내용 수정은 소유자만)")
    if "agent_id" in changes:
        _check_agent(session, h.owner, changes["agent_id"])
    for key, value in changes.items():
        setattr(h, key, value)
    audit.record(session, user, "webhook.update", target_type="webhook", target_id=h.id,
                 detail={"changed": sorted(changes), "owner": h.owner.username})
    return _out(session, h, user)


@router.delete("/webhooks/{webhook_id}", status_code=204)
def delete_webhook(webhook_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    h = _get(session, webhook_id, user)
    owner = h.owner.username
    session.delete(h)
    audit.record(session, user, "webhook.delete", target_type="webhook", target_id=webhook_id, detail={"owner": owner})


@router.post("/webhooks/{webhook_id}/rotate-token", response_model=WebhookWithToken,
             summary="토큰 재발급 (소유자, 기존 토큰 즉시 무효)")
def rotate_token(webhook_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    h = _get(session, webhook_id, user, owner_only=True)
    token = new_token()
    h.token_hash, h.token_hint = hash_token(token), token[-4:]
    audit.record(session, user, "webhook.rotate_token", target_type="webhook", target_id=h.id)
    return {**_out(session, h, user), "token": token}


@router.post("/webhooks/{webhook_id}/test", response_model=WebhookEventOut,
             summary="시험 실행 (소유자). 토큰 없이 예시 이벤트로 실제 실행하고 결과까지 대기")
def test_webhook(webhook_id: int, body: WebhookTestRequest, user: User = Depends(get_current_user),
                 session: Session = Depends(get_session)):
    h = _get(session, webhook_id, user, owner_only=True)
    size = len(json.dumps(body.payload, ensure_ascii=False).encode())
    event = _new_event(session, h, body.payload, size, "test")
    return _event_out(run_event(session, h, event, body.payload), True)


@router.get("/webhooks/{webhook_id}/events", response_model=list[WebhookEventOut], summary="수신 이력 (최신순)")
def list_events(webhook_id: int, limit: int = Query(20, ge=1, le=200), user: User = Depends(get_current_user),
                session: Session = Depends(get_session)):
    h = _get(session, webhook_id, user, read=True)
    return [_event_out(e, h.owner_id == user.id) for e in h.events[:limit]]
