"""커넥터 관리.

등록 절차 (2인 통제)
  1. 제작자·관리자가 등록을 요청한다 → pending. 허용 주소 목록 안이면 기능 목록을 미리 읽어 승인자가 볼 수 있게 한다
  2. 요청자가 아닌 관리자가 도구 목록·설명을 보고 승인한다 → 도구로 등록 (반려하면 등록하지 않음)
  3. 이후 동기화에서 새로 생기거나 설명이 바뀐 도구는 관리자가 검토(승인)하기 전까지 등록하지 않는다
  4. 승인된 커넥터의 연결 정보(주소·인증·쓰기 허용)를 바꾸면 다시 승인을 받아야 한다
"""
import os

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, connectors
from ..db import Connector, ToolPolicy, User, get_session, utcnow
from ..governance_store import set_setting
from ..policy import can_see_all, is_admin
from ..scheduler import as_utc
from ..schemas import (AllowedHosts, ConnectorCreate, ConnectorDecision, ConnectorOut, ConnectorTool, ConnectorUpdate,
                       ToolReviewRequest)
from ..security import require_roles
from ..tools import REGISTRY
from .common import get_or_404

router = APIRouter(prefix="/connectors", tags=["connectors"])
admin_only = require_roles("admin")
requesters = require_roles("admin", "builder")  # 등록 요청은 제작자도 가능 (승인은 관리자)
viewers = require_roles("admin", "security", "builder")  # 조회: 보안 담당자는 전체를 보기만 한다

# 이 값이 바뀌면 외부 시스템에서 기능 목록을 다시 읽고, 승인된 커넥터면 다시 승인을 받는다
CONNECTION_FIELDS = {"type", "url", "base_url", "auth_header", "auth_prefix", "secret_env", "allow_write",
                     "identity_secret_env"}


def _local(dt) -> str | None:
    return as_utc(dt).astimezone().strftime("%Y-%m-%d %H:%M:%S") if dt else None


def _out(c: Connector) -> ConnectorOut:
    cache = c.tools_cache if isinstance(c.tools_cache, dict) else {}
    tools = [ConnectorTool(name=(n := connectors.platform_tool_name(c.name, t["name"])), original_name=t["name"],
                           description=t["description"], method=t.get("method"), path=t.get("path"),
                           read_only=t.get("read_only", True), registered=n in REGISTRY,
                           review=connectors.review_status(c, t), input_schema=t.get("input_schema"))
             for t in cache.get("tools", [])]
    return ConnectorOut(
        id=c.id, name=c.name, display_name=c.display_name, description=c.description, type=c.type, url=c.url,
        base_url=c.base_url, resolved_base_url=cache.get("base_url"), auth_header=c.auth_header,
        auth_prefix=c.auth_prefix, secret_env=c.secret_env,
        secret_configured=bool(os.getenv(c.secret_env)) if c.secret_env else None,
        identity_secret_env=c.identity_secret_env,
        identity_configured=bool(os.getenv(c.identity_secret_env)) if c.identity_secret_env else None,
        forward_user=c.forward_user, allow_write=c.allow_write, default_risk=c.default_risk,
        default_roles=c.default_roles, default_departments=c.default_departments, enabled=c.enabled,
        status=c.status, status_message=c.status_message, last_synced_local=_local(c.last_synced_at),
        tools=tools, created_by=c.created_by, approval_status=c.approval_status or "approved",
        requested_by=c.requested_by, approved_by=c.approved_by, approved_local=_local(c.approved_at),
        review_note=c.review_note, tools_pending_review=sum(t.review == "pending" for t in tools) if connectors.is_approved(c) else 0,
    )


def _get_visible(session: Session, connector_id: int, user: User) -> Connector:
    """관리자·보안 담당자는 전부, 제작자는 자기가 요청한 커넥터만."""
    c = session.get(Connector, connector_id)
    if c is None or not (can_see_all(user) or c.created_by == user.username):
        raise HTTPException(404, f"Connector {connector_id} 를 찾을 수 없습니다")
    return c


# ---------- 허용 주소 목록 ----------

@router.get("/allowed-hosts", response_model=AllowedHosts, summary="커넥터가 연결할 수 있는 호스트 목록")
def get_allowed_hosts(_: User = Depends(viewers), session: Session = Depends(get_session)):
    return {"hosts": connectors.allowed_hosts(session)}


@router.put("/allowed-hosts", response_model=AllowedHosts,
            summary="허용 호스트 변경 (관리자). 목록에서 빠진 호스트의 도구는 즉시 호출이 막힘")
def set_allowed_hosts(body: AllowedHosts, admin: User = Depends(admin_only), session: Session = Depends(get_session)):
    hosts = list(dict.fromkeys(h.strip().lower() for h in body.hosts if h.strip()))
    before = connectors.allowed_hosts(session)
    set_setting(session, "connector_allowed_hosts", hosts)
    audit.record(session, admin, "connector.allowed_hosts", target_type="setting", target_id="connector_allowed_hosts",
                 detail={"added": sorted(set(hosts) - set(before)), "removed": sorted(set(before) - set(hosts))})
    return {"hosts": hosts}


# ---------- 등록 요청 · 승인 ----------

@router.get("", response_model=list[ConnectorOut], summary="커넥터 목록 (관리자·보안 담당자: 전체, 제작자: 내 요청)")
def list_connectors(user: User = Depends(viewers), session: Session = Depends(get_session)):
    stmt = select(Connector).order_by(Connector.id)
    if not can_see_all(user):
        stmt = stmt.where(Connector.created_by == user.username)
    return [_out(c) for c in session.scalars(stmt)]


@router.post("", response_model=ConnectorOut, status_code=201,
             summary="등록 요청 (제작자·관리자) → 승인 대기. 허용 주소면 기능 목록을 미리 읽음 (도구 등록은 승인 후)")
def create_connector(body: ConnectorCreate, user: User = Depends(requesters), session: Session = Depends(get_session)):
    if session.scalar(select(Connector).where(Connector.name == body.name)):
        raise HTTPException(409, f"이미 있는 커넥터 이름입니다: {body.name}")
    try:
        connectors.check_hosts(session, body.url, body.base_url)
    except ValueError as e:
        audit.record(session, user, "connector.request", target_type="connector", target_id=body.name,
                     outcome="denied", detail={"reason": "host_not_allowed", "url": body.url})
        raise HTTPException(400, str(e))
    c = Connector(**body.model_dump(), created_by=user.username, requested_by=user.username, approval_status="pending")
    session.add(c)
    session.flush()
    connectors.sync(session, c)
    audit.record(session, user, "connector.request", target_type="connector", target_id=c.name,
                 detail={"type": c.type, "url": c.url, "status": c.status, "tools": len(_out(c).tools)})
    return _out(c)


@router.post("/{connector_id}/approve", response_model=ConnectorOut,
             summary="등록 승인 (요청자가 아닌 관리자). 지금 보이는 도구 설명도 함께 승인되어 도구로 등록")
def approve_connector(connector_id: int, body: ConnectorDecision, admin: User = Depends(admin_only),
                      session: Session = Depends(get_session)):
    c = get_or_404(session, Connector, connector_id)
    if c.approval_status != "pending":
        raise HTTPException(409, f"승인 대기 상태가 아닙니다 ({c.approval_status or 'approved'})")
    if c.requested_by == admin.username:
        audit.record(session, admin, "connector.approve", target_type="connector", target_id=c.name, outcome="denied",
                     detail={"reason": "self_approval"})
        raise HTTPException(403, "요청한 사람은 승인할 수 없습니다 (다른 관리자가 승인)")
    c.approval_status, c.approved_by, c.approved_at, c.review_note = "approved", admin.username, utcnow(), body.note
    connectors.mark_reviews(c, [t["name"] for t in (c.tools_cache or {}).get("tools", [])], "approved", admin.username)
    connectors.register(c)
    connectors.ensure_tool_policies(session)
    audit.record(session, admin, "connector.approve", target_type="connector", target_id=c.name,
                 detail={"requested_by": c.requested_by, "tools": len(_out(c).tools), "note": body.note})
    return _out(c)


@router.post("/{connector_id}/reject", response_model=ConnectorOut, summary="등록 반려 (관리자). 도구로 등록하지 않음")
def reject_connector(connector_id: int, body: ConnectorDecision, admin: User = Depends(admin_only),
                     session: Session = Depends(get_session)):
    c = get_or_404(session, Connector, connector_id)
    if c.approval_status != "pending":
        raise HTTPException(409, f"승인 대기 상태가 아닙니다 ({c.approval_status or 'approved'})")
    c.approval_status, c.approved_by, c.approved_at, c.review_note = "rejected", admin.username, utcnow(), body.note
    connectors.register(c)  # 등록 해제
    audit.record(session, admin, "connector.reject", target_type="connector", target_id=c.name,
                 detail={"requested_by": c.requested_by, "note": body.note})
    return _out(c)


@router.post("/{connector_id}/tools/review", response_model=ConnectorOut,
             summary="도구 설명 검토 (관리자): 새로 생기거나 설명이 바뀐 도구를 승인(등록)·반려")
def review_tools(connector_id: int, body: ToolReviewRequest, admin: User = Depends(admin_only),
                 session: Session = Depends(get_session)):
    c = get_or_404(session, Connector, connector_id)
    known = {t["name"] for t in (c.tools_cache or {}).get("tools", [])}
    unknown = (set(body.approve) | set(body.reject)) - known
    if unknown:
        raise HTTPException(400, f"이 커넥터에 없는 도구: {', '.join(sorted(unknown))}")
    connectors.mark_reviews(c, body.approve, "approved", admin.username)
    connectors.mark_reviews(c, body.reject, "rejected", admin.username)
    connectors.register(c)
    connectors.ensure_tool_policies(session)
    audit.record(session, admin, "connector.tool_review", target_type="connector", target_id=c.name,
                 detail={"approved": sorted(body.approve), "rejected": sorted(body.reject)})
    return _out(c)


# ---------- 조회 · 수정 ----------

@router.get("/{connector_id}", response_model=ConnectorOut)
def get_connector(connector_id: int, user: User = Depends(viewers), session: Session = Depends(get_session)):
    return _out(_get_visible(session, connector_id, user))


@router.patch("/{connector_id}", response_model=ConnectorOut,
              summary="수정 (관리자). 연결 정보가 바뀌면 다시 동기화 + 다시 승인 필요, 사용/중지는 즉시 도구 등록·해제")
def update_connector(connector_id: int, body: ConnectorUpdate, admin: User = Depends(admin_only),
                     session: Session = Depends(get_session)):
    c = get_or_404(session, Connector, connector_id)
    changes = body.model_dump(exclude_unset=True)
    if {"url", "base_url"} & set(changes):
        try:
            connectors.check_hosts(session, changes.get("url", c.url), changes.get("base_url", c.base_url))
        except ValueError as e:
            raise HTTPException(400, str(e))
    for key, value in changes.items():
        setattr(c, key, value)
    reapproval = bool(CONNECTION_FIELDS & set(changes)) and connectors.is_approved(c)
    if reapproval:
        # 연결 대상·인증·쓰기 허용이 바뀌면 다른 관리자의 승인을 다시 받는다 (그동안 도구 등록 해제)
        c.approval_status, c.requested_by, c.approved_by, c.approved_at = "pending", admin.username, None, None
    if CONNECTION_FIELDS & set(changes):
        connectors.sync(session, c)
    else:
        connectors.register(c)
    audit.record(session, admin, "connector.update", target_type="connector", target_id=c.name,
                 detail={"changed": sorted(changes), "status": c.status, "reapproval": reapproval})
    return _out(c)


@router.post("/{connector_id}/sync", response_model=ConnectorOut,
             summary="외부 시스템에서 기능 목록을 다시 읽음 (연결 시험). 새로 생기거나 바뀐 도구는 검토 대기")
def sync_connector(connector_id: int, admin: User = Depends(admin_only), session: Session = Depends(get_session)):
    c = get_or_404(session, Connector, connector_id)
    connectors.sync(session, c)
    audit.record(session, admin, "connector.sync", target_type="connector", target_id=c.name,
                 outcome="success" if c.status == "ok" else "error",
                 detail={"status": c.status, "message": c.status_message})
    return _out(c)


@router.post("/{connector_id}/apply-defaults", response_model=ConnectorOut,
             summary="이 커넥터의 모든 도구 권한을 커넥터 기본값(역할·부서)으로 덮어씀 (쓰기 도구는 관리자만 유지)")
def apply_defaults(connector_id: int, admin: User = Depends(admin_only), session: Session = Depends(get_session)):
    c = get_or_404(session, Connector, connector_id)
    out = _out(c)
    for t in out.tools:
        row = session.get(ToolPolicy, t.name) or ToolPolicy(tool_name=t.name, enabled=True)
        session.add(row)
        row.allowed_roles = ["admin"] if not t.read_only else c.default_roles
        row.allowed_departments = c.default_departments
        row.updated_by = admin.username
    audit.record(session, admin, "connector.apply_defaults", target_type="connector", target_id=c.name,
                 detail={"tools": len(out.tools), "roles": c.default_roles, "departments": c.default_departments})
    return out


@router.delete("/{connector_id}", status_code=204,
               summary="삭제 (관리자, 또는 승인 전 요청을 낸 제작자). 도구 등록 해제 + 도구 권한·개인별 권한 삭제")
def delete_connector(connector_id: int, user: User = Depends(requesters), session: Session = Depends(get_session)):
    c = _get_visible(session, connector_id, user)
    if not is_admin(user) and connectors.is_approved(c):
        raise HTTPException(403, "승인된 커넥터는 관리자만 삭제할 수 있습니다")
    name = c.name
    connectors.unregister(name)
    connectors.purge_policies(session, name)
    session.delete(c)
    audit.record(session, user, "connector.delete", target_type="connector", target_id=name)
