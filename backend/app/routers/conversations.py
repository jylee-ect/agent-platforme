from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import Conversation, Message, User, get_session
from ..policy import can_access_conversation, can_view_agent
from ..runtime import run_agent
from ..schemas import ChatRequest, ChatResponse, ConversationCreate, ConversationOut, MessageOut
from ..security import get_current_user
from .agents import get_visible_agent

router = APIRouter(tags=["conversations"])


def get_own_conversation(session: Session, conversation_id: int, user: User) -> Conversation:
    conv = session.get(Conversation, conversation_id)
    if conv is None or not can_access_conversation(user, conv):
        raise HTTPException(404, f"Conversation {conversation_id} 를 찾을 수 없습니다")
    return conv


@router.get("/conversations", response_model=list[ConversationOut], summary="내 대화 목록")
def list_conversations(agent_id: int | None = None, source: str | None = None, limit: int = 100,
                       user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    stmt = select(Conversation).where(Conversation.user_id == user.id).order_by(Conversation.id.desc()).limit(limit)
    if agent_id is not None:
        stmt = stmt.where(Conversation.agent_id == agent_id)
    if source:
        stmt = stmt.where(Conversation.source == source)
    return session.scalars(stmt).all()


@router.post("/conversations", response_model=ConversationOut, status_code=201)
def create_conversation(body: ConversationCreate, user: User = Depends(get_current_user),
                        session: Session = Depends(get_session)):
    get_visible_agent(session, body.agent_id, user)
    conv = Conversation(agent_id=body.agent_id, user_id=user.id, **({"title": body.title} if body.title else {}))
    session.add(conv)
    session.commit()
    return conv


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int, user: User = Depends(get_current_user),
                        session: Session = Depends(get_session)):
    session.delete(get_own_conversation(session, conversation_id, user))
    audit.record(session, user, "conversation.delete", target_type="conversation", target_id=conversation_id)


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
def list_messages(conversation_id: int, user: User = Depends(get_current_user),
                  session: Session = Depends(get_session)):
    get_own_conversation(session, conversation_id, user)
    return session.scalars(
        select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
    ).all()


@router.post("/conversations/{conversation_id}/chat", response_model=ChatResponse)
def chat(conversation_id: int, body: ChatRequest, user: User = Depends(get_current_user),
         session: Session = Depends(get_session)):
    conv = get_own_conversation(session, conversation_id, user)
    # 대화를 만든 뒤 에이전트 공개 범위가 바뀌었을 수 있으므로 매번 다시 확인한다
    if not can_view_agent(user, conv.agent):
        audit.record(session, user, "chat", target_type="conversation", target_id=conv.id, outcome="denied",
                     detail={"reason": "agent_not_visible", "agent_id": conv.agent_id})
        raise HTTPException(403, "이 에이전트를 사용할 권한이 없습니다")
    try:
        return run_agent(session, conv, user, body.message)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"에이전트 실행 실패: {type(e).__name__}: {e}")
