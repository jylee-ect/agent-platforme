"""MCP 연결 관리: AI 클라이언트(Claude 등)가 OAuth 로 연결한 목록을 보고 개별로 끊는다.

연결 1건 = 한 번의 로그인에서 나온 토큰 묶음(family). 본인은 자기 연결을, 관리자·보안 담당자는 모든 사용자의 연결을 본다 (남의 연결을 끊는 것은 관리자만).
포털 플레이그라운드가 쓰는 내부 토큰(10분짜리)은 연결로 보지 않는다.
"""
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import audit
from ..db import OAuthClient, OAuthGrant, User, get_session
from ..mcp_oauth import PLAYGROUND_CLIENT
from ..policy import can_see_all, is_admin
from ..schemas import McpConnectionOut
from ..security import get_current_user

router = APIRouter(tags=["mcp-connections"])


def _dt(epoch: float | None) -> datetime | None:
    return datetime.fromtimestamp(epoch, timezone.utc) if epoch else None


@router.get("/mcp-connections", response_model=list[McpConnectionOut],
            summary="내 MCP 연결 (관리자·보안 담당자는 all=true 로 전체). 최근 연결 순")
def list_connections(all: bool = Query(False), user: User = Depends(get_current_user),
                     session: Session = Depends(get_session)):
    # 갱신 토큰이 살아 있는 묶음 = 다시 로그인하지 않고 계속 쓸 수 있는 연결
    stmt = select(OAuthGrant).where(OAuthGrant.kind == "refresh", OAuthGrant.expires_at >= time.time(),
                                    OAuthGrant.client_id != PLAYGROUND_CLIENT, OAuthGrant.family_id.is_not(None))
    if not (all and can_see_all(user)):
        stmt = stmt.where(OAuthGrant.user_id == user.id)
    families: dict[str, OAuthGrant] = {}
    for row in session.scalars(stmt.order_by(OAuthGrant.id)):
        families[row.family_id] = row  # 묶음마다 가장 최근 갱신 토큰 하나
    names = {c.client_id: c.client_name for c in session.scalars(
        select(OAuthClient).where(OAuthClient.client_id.in_({r.client_id for r in families.values()})))} if families else {}
    users = {u.id: u.username for u in session.scalars(
        select(User).where(User.id.in_({r.user_id for r in families.values()})))} if families else {}
    result = [McpConnectionOut(id=fid, user_id=r.user_id, username=users.get(r.user_id), client_id=r.client_id,
                               client_name=names.get(r.client_id), connected_at=_dt((r.params or {}).get("started")),
                               expires_at=_dt(r.expires_at))
              for fid, r in families.items()]
    return sorted(result, key=lambda c: c.connected_at or c.expires_at, reverse=True)


@router.delete("/mcp-connections/{connection_id}", status_code=204,
               summary="MCP 연결 끊기 (본인 또는 관리자). 그 연결의 토큰이 모두 즉시 무효가 된다")
def disconnect(connection_id: str, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    row = session.scalar(select(OAuthGrant).where(OAuthGrant.family_id == connection_id,
                                                  OAuthGrant.client_id != PLAYGROUND_CLIENT).limit(1))
    # 남의 연결은 존재 여부도 알리지 않는다
    if row is None or not (row.user_id == user.id or is_admin(user)):
        raise HTTPException(404, "연결을 찾을 수 없습니다")
    owner = session.get(User, row.user_id)
    removed = session.execute(delete(OAuthGrant).where(OAuthGrant.family_id == connection_id)).rowcount
    audit.record(session, user, "mcp.disconnect", target_type="oauth_family", target_id=connection_id,
                 detail={"client_id": row.client_id, "owner": owner.username if owner else None,
                         "by_admin": row.user_id != user.id, "tokens_removed": removed})
