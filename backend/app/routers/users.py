from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import audit
from ..config import AUTH_MODE, SESSION_COOKIE_SECURE, SESSION_TTL_HOURS
from ..db import Agent, Conversation, OAuthGrant, Orchestration, Schedule, User, UserToolOverride, Webhook, get_session
from ..governance_store import effective_token_limit, revoke_user_grants, tokens_used_today
from ..policy import SEE_ALL_ROLES
from ..schemas import DirectoryEntry, LoginRequest, MeOut, Persona, UserCreate, UserOut, UserUpdate, UserWithKey
from ..security import (SESSION_COOKIE, create_session, delete_session, generate_api_key, get_current_user, hash_api_key,
                        require_roles, same_origin)
from .common import get_or_404

router = APIRouter(tags=["users"])
admin_only = require_roles("admin")


@router.get("/auth/personas", response_model=list[Persona], summary="(mock 모드) 로그인 화면용 사용자 목록 — 인증 불필요")
def personas(session: Session = Depends(get_session)):
    if AUTH_MODE != "mock":
        raise HTTPException(404, "mock 모드에서만 제공합니다")
    return session.scalars(select(User).where(User.is_active.is_(True)).order_by(User.id)).all()


def me_out(session: Session, user: User) -> MeOut:
    limit, source = effective_token_limit(session, user)
    return MeOut(**UserOut.model_validate(user).model_dump(), tokens_today=tokens_used_today(session, user),
                 effective_token_limit=limit, token_limit_source=source)


@router.post("/auth/login", response_model=MeOut,
             summary="웹 화면 로그인 — 인증 불필요. 세션 쿠키(HttpOnly)를 내려준다. mock 모드는 아이디, 그 외는 API 키")
def login(body: LoginRequest, request: Request, response: Response, session: Session = Depends(get_session)):
    if not same_origin(request):  # 다른 사이트가 피해자를 공격자 계정으로 로그인시키는 것(login CSRF) 방지
        raise HTTPException(403, "다른 출처에서 온 요청은 받지 않습니다")
    if body.api_key:
        user, method = session.scalar(select(User).where(User.api_key_hash == hash_api_key(body.api_key.strip()))), "api_key"
    elif AUTH_MODE == "mock" and body.username:
        user, method = session.scalar(select(User).where(User.username == body.username)), "mock"
    else:
        raise HTTPException(400, "아이디(mock 모드) 또는 API 키가 필요합니다")
    if user is None or not user.is_active:
        audit.record(session, user, "auth.failed", outcome="denied", detail={"reason": "login_failed", "method": method})
        raise HTTPException(401, "등록되지 않았거나 비활성화된 사용자입니다")
    token = create_session(session, user)
    audit.record(session, user, "auth.login", target_type="user", target_id=user.id, detail={"method": method})
    response.set_cookie(SESSION_COOKIE, token, max_age=int(SESSION_TTL_HOURS * 3600), httponly=True, samesite="strict",
                        secure=SESSION_COOKIE_SECURE, path="/")
    return me_out(session, user)


@router.post("/auth/logout", status_code=204, summary="웹 화면 로그아웃 (세션 삭제) — 세션이 없어도 204")
def logout(request: Request, response: Response, session: Session = Depends(get_session)):
    if not same_origin(request):
        raise HTTPException(403, "다른 출처에서 온 요청은 받지 않습니다")
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        user_id = delete_session(session, token)
        audit.record(session, session.get(User, user_id) if user_id else None, "auth.logout")
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/me", response_model=MeOut, summary="내 정보와 오늘 토큰 사용량")
def me(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    return me_out(session, user)


@router.get("/directory", response_model=list[DirectoryEntry], summary="활성 사용자 목록 (에이전트 개인 공유용)")
def directory(_: User = Depends(get_current_user), session: Session = Depends(get_session)):
    return session.scalars(select(User).where(User.is_active.is_(True)).order_by(User.username)).all()


@router.get("/departments", response_model=list[str], summary="등록된 부서 목록")
def departments(_: User = Depends(get_current_user), session: Session = Depends(get_session)):
    return sorted(d for d in session.scalars(select(User.department).distinct()) if d)


@router.get("/users", response_model=list[UserOut], summary="사용자 목록 (관리자·보안 담당자)")
def list_users(_: User = Depends(require_roles(*SEE_ALL_ROLES)), session: Session = Depends(get_session)):
    return session.scalars(select(User).order_by(User.id)).all()


@router.post("/users", response_model=UserWithKey, status_code=201, summary="사용자 생성 (API 키는 응답에서 한 번만 표시)")
def create_user(body: UserCreate, admin: User = Depends(admin_only), session: Session = Depends(get_session)):
    key = generate_api_key()
    user = User(**body.model_dump(), api_key_hash=hash_api_key(key))
    session.add(user)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, f"이미 있는 사용자 이름입니다: {body.username}")
    audit.record(session, admin, "user.create", target_type="user", target_id=user.id,
                 detail={"username": user.username, "role": user.role, "clearance": user.clearance})
    return UserWithKey(**UserOut.model_validate(user).model_dump(), api_key=key)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: UserUpdate, admin: User = Depends(admin_only),
                session: Session = Depends(get_session)):
    user = get_or_404(session, User, user_id)
    changes = body.model_dump(exclude_unset=True)
    if user.id == admin.id and (changes.get("role", "admin") != "admin" or changes.get("is_active") is False):
        raise HTTPException(400, "자기 자신의 관리자 권한을 해제하거나 비활성화할 수 없습니다")
    for key, value in changes.items():
        setattr(user, key, value)
    if changes.get("is_active") is False:
        revoke_user_grants(session, user.id)  # MCP 커넥터(OAuth) 토큰과 웹 세션도 즉시 무효
    elif changes.get("mcp_allowed") is False:
        session.execute(delete(OAuthGrant).where(OAuthGrant.user_id == user.id))  # MCP 연결만 끊는다 (웹 로그인은 유지)
    audit.record(session, admin, "user.update", target_type="user", target_id=user.id, detail=changes)
    return user


@router.post("/users/{user_id}/rotate-key", response_model=UserWithKey, summary="API 키 재발급 (기존 키 즉시 무효)")
def rotate_key(user_id: int, admin: User = Depends(admin_only), session: Session = Depends(get_session)):
    user = get_or_404(session, User, user_id)
    key = generate_api_key()
    user.api_key_hash = hash_api_key(key)
    # 옛 키로 로그인해 받은 MCP 커넥터(OAuth) 토큰도 끊는다 (키 유출 대응)
    revoked = revoke_user_grants(session, user.id)
    audit.record(session, admin, "user.rotate_key", target_type="user", target_id=user.id,
                 detail={"oauth_grants_revoked": revoked})
    return UserWithKey(**UserOut.model_validate(user).model_dump(), api_key=key)


@router.delete("/users/{user_id}", status_code=204, summary="사용자 삭제 (소유 에이전트·대화가 없을 때만. 보통은 비활성화 사용)")
def delete_user(user_id: int, admin: User = Depends(admin_only), session: Session = Depends(get_session)):
    user = get_or_404(session, User, user_id)
    if user.id == admin.id:
        raise HTTPException(400, "자기 자신은 삭제할 수 없습니다")
    owned = session.scalar(select(func.count()).select_from(Agent).where(Agent.owner_id == user.id))
    convs = session.scalar(select(func.count()).select_from(Conversation).where(Conversation.user_id == user.id))
    convs += session.scalar(select(func.count()).select_from(Orchestration).where(Orchestration.user_id == user.id))
    if owned or convs:
        raise HTTPException(409, f"소유 에이전트 {owned}개, 대화 {convs}개가 있어 삭제할 수 없습니다. 비활성화하세요.")
    username = user.username
    # 사용자에게 딸린 설정(스케줄·웹훅·개인별 도구 권한)은 함께 지운다
    for s in session.scalars(select(Schedule).where(Schedule.owner_id == user.id)):
        session.delete(s)
    for h in session.scalars(select(Webhook).where(Webhook.owner_id == user.id)):
        session.delete(h)
    session.execute(delete(UserToolOverride).where(UserToolOverride.user_id == user.id))
    revoke_user_grants(session, user.id)
    session.delete(user)
    audit.record(session, admin, "user.delete", target_type="user", target_id=user_id, detail={"username": username})
