from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import audit
from ..config import AUTH_MODE
from ..db import Agent, Conversation, Schedule, User, UserToolOverride, get_session
from ..governance_store import effective_token_limit, tokens_used_today
from ..schemas import DirectoryEntry, MeOut, Persona, UserCreate, UserOut, UserUpdate, UserWithKey
from ..security import generate_api_key, get_current_user, hash_api_key, require_roles
from .common import get_or_404

router = APIRouter(tags=["users"])
admin_only = require_roles("admin")


@router.get("/auth/personas", response_model=list[Persona], summary="(mock 모드) 로그인 화면용 사용자 목록 — 인증 불필요")
def personas(session: Session = Depends(get_session)):
    if AUTH_MODE != "mock":
        raise HTTPException(404, "mock 모드에서만 제공합니다")
    return session.scalars(select(User).where(User.is_active.is_(True)).order_by(User.id)).all()


@router.get("/me", response_model=MeOut, summary="내 정보와 오늘 토큰 사용량")
def me(user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    limit, source = effective_token_limit(session, user)
    return MeOut(**UserOut.model_validate(user).model_dump(), tokens_today=tokens_used_today(session, user),
                 effective_token_limit=limit, token_limit_source=source)


@router.get("/directory", response_model=list[DirectoryEntry], summary="활성 사용자 목록 (에이전트 개인 공유용)")
def directory(_: User = Depends(get_current_user), session: Session = Depends(get_session)):
    return session.scalars(select(User).where(User.is_active.is_(True)).order_by(User.username)).all()


@router.get("/departments", response_model=list[str], summary="등록된 부서 목록")
def departments(_: User = Depends(get_current_user), session: Session = Depends(get_session)):
    return sorted(d for d in session.scalars(select(User.department).distinct()) if d)


@router.get("/users", response_model=list[UserOut])
def list_users(_: User = Depends(admin_only), session: Session = Depends(get_session)):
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
    audit.record(session, admin, "user.update", target_type="user", target_id=user.id, detail=changes)
    return user


@router.post("/users/{user_id}/rotate-key", response_model=UserWithKey, summary="API 키 재발급 (기존 키 즉시 무효)")
def rotate_key(user_id: int, admin: User = Depends(admin_only), session: Session = Depends(get_session)):
    user = get_or_404(session, User, user_id)
    key = generate_api_key()
    user.api_key_hash = hash_api_key(key)
    audit.record(session, admin, "user.rotate_key", target_type="user", target_id=user.id)
    return UserWithKey(**UserOut.model_validate(user).model_dump(), api_key=key)


@router.delete("/users/{user_id}", status_code=204, summary="사용자 삭제 (소유 에이전트·대화가 없을 때만. 보통은 비활성화 사용)")
def delete_user(user_id: int, admin: User = Depends(admin_only), session: Session = Depends(get_session)):
    user = get_or_404(session, User, user_id)
    if user.id == admin.id:
        raise HTTPException(400, "자기 자신은 삭제할 수 없습니다")
    owned = session.scalar(select(func.count()).select_from(Agent).where(Agent.owner_id == user.id))
    convs = session.scalar(select(func.count()).select_from(Conversation).where(Conversation.user_id == user.id))
    if owned or convs:
        raise HTTPException(409, f"소유 에이전트 {owned}개, 대화 {convs}개가 있어 삭제할 수 없습니다. 비활성화하세요.")
    username = user.username
    # 사용자에게 딸린 설정(스케줄·개인별 도구 권한)은 함께 지운다
    for s in session.scalars(select(Schedule).where(Schedule.owner_id == user.id)):
        session.delete(s)
    session.execute(delete(UserToolOverride).where(UserToolOverride.user_id == user.id))
    session.delete(user)
    audit.record(session, admin, "user.delete", target_type="user", target_id=user_id, detail={"username": username})
