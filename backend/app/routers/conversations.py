from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import audit
from ..db import Conversation, GeneratedFile, Message, User, get_session
from ..policy import can_access_conversation, can_view_agent
from ..runtime import agent_events, approval_out, decide_approval, pending_approvals, run_agent
from ..schemas import (ApprovalDecision, ApprovalOut, ApprovalResult, ChatRequest, ChatResponse, ConversationCreate,
                       ConversationOut, MessageOut)
from ..security import get_current_user
from ..streaming import stream_events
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
    session.execute(delete(GeneratedFile).where(GeneratedFile.conversation_id == conversation_id))  # 대화에서 만든 파일도
    audit.record(session, user, "conversation.delete", target_type="conversation", target_id=conversation_id)


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
def list_messages(conversation_id: int, user: User = Depends(get_current_user),
                  session: Session = Depends(get_session)):
    get_own_conversation(session, conversation_id, user)
    return session.scalars(
        select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
    ).all()


def _check_agent_visible(session: Session, conv: Conversation, user: User) -> None:
    # 대화를 만든 뒤 에이전트 공개 범위가 바뀌었을 수 있으므로 매번 다시 확인한다
    if not can_view_agent(user, conv.agent):
        audit.record(session, user, "chat", target_type="conversation", target_id=conv.id, outcome="denied",
                     detail={"reason": "agent_not_visible", "agent_id": conv.agent_id})
        raise HTTPException(403, "이 에이전트를 사용할 권한이 없습니다")


def _run(session: Session, conv: Conversation, user: User, text: str | None, stream: bool):
    """text=None 이면 승인 처리 뒤 이어서 실행. stream 이면 SSE, 아니면 최종 결과."""
    if stream:
        conv_id, user_id = conv.id, user.id
        return stream_events(lambda s: agent_events(s, s.get(Conversation, conv_id), s.get(User, user_id), text,
                                                    stream=True))
    try:
        return run_agent(session, conv, user, text)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"에이전트 실행 실패: {type(e).__name__}: {e}")


@router.post("/conversations/{conversation_id}/chat", response_model=ChatResponse,
             responses={200: {"content": {"text/event-stream": {}},
                              "description": "stream=true 면 SSE: start · delta · tool_start · tool_end · "
                                             "approval_required · done · error 이벤트"},
                        409: {"description": "승인을 기다리는 도구 실행이 있음"}})
def chat(conversation_id: int, body: ChatRequest, user: User = Depends(get_current_user),
         session: Session = Depends(get_session)):
    conv = get_own_conversation(session, conversation_id, user)
    _check_agent_visible(session, conv, user)
    return _run(session, conv, user, body.message, body.stream)


@router.get("/conversations/{conversation_id}/approvals", response_model=list[ApprovalOut],
            summary="승인을 기다리는 도구 호출 (본인 대화)")
def list_approvals(conversation_id: int, user: User = Depends(get_current_user),
                   session: Session = Depends(get_session)):
    get_own_conversation(session, conversation_id, user)
    return [approval_out(a) for a in pending_approvals(session, conversation_id)]


@router.post("/conversations/{conversation_id}/approvals/{approval_id}", response_model=ApprovalResult,
             summary="도구 호출 승인(실행)·거부. 모든 승인이 끝나면 이어서 실행해 답변까지 돌려줌",
             responses={200: {"content": {"text/event-stream": {}},
                              "description": "stream=true 이고 남은 승인이 없으면 이어서 실행한 결과를 SSE 로"}})
def decide(conversation_id: int, approval_id: int, body: ApprovalDecision, user: User = Depends(get_current_user),
           session: Session = Depends(get_session)):
    conv = get_own_conversation(session, conversation_id, user)
    _check_agent_visible(session, conv, user)
    a = decide_approval(session, conv, user, approval_id, body.decision == "approve")
    remaining = pending_approvals(session, conv.id)
    if remaining:
        return {"approval": approval_out(a), "remaining": [approval_out(x) for x in remaining], "chat": None}
    if body.stream:
        return _run(session, conv, user, None, True)
    return {"approval": approval_out(a), "remaining": [], "chat": _run(session, conv, user, None, False)}
