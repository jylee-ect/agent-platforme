"""에이전트 실행 루프: GPT 호출 → 도구 실행 → 결과 전달을 최종 답변이 나올 때까지 반복한다."""
import json
from functools import lru_cache

from fastapi import HTTPException
from openai import OpenAI
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .config import GPT_API_KEY, GPT_BASE_URL, MAX_AGENT_STEPS, PII_MASKING
from .context import ToolContext, tool_context
from .db import Agent, Conversation, Message, User
from .governance_store import effective_token_limit, load_tool_policies, tokens_used_today
from .guardrails import mask_pii
from .policy import tool_denial_reason
from .tools import REGISTRY


@lru_cache
def get_client() -> OpenAI:
    if not GPT_API_KEY:
        raise HTTPException(500, "환경변수 GPT_API 가 설정되지 않았습니다")
    return OpenAI(api_key=GPT_API_KEY, base_url=GPT_BASE_URL)


def ensure_token_budget(session: Session, user: User, action: str, **detail) -> None:
    """오늘 사용량이 한도 이상이면 감사(denied) 후 429."""
    limit, _ = effective_token_limit(session, user)
    if limit:
        used = tokens_used_today(session, user)
        if used >= limit:
            audit.record(session, user, action, outcome="denied",
                         detail={"reason": "daily_token_limit", "used": used, "limit": limit, **detail})
            raise HTTPException(429, f"오늘 토큰 한도({limit:,})를 모두 사용했습니다 (사용 {used:,})")


def run_agent(session: Session, conversation: Conversation, user: User, user_text: str) -> dict:
    agent: Agent = conversation.agent

    ensure_token_budget(session, user, "chat", agent_id=agent.id, conversation_id=conversation.id)

    pii_masked: dict[str, int] = {}
    if PII_MASKING:
        user_text, pii_masked = mask_pii(user_text)

    # 도구 권한은 '요청한 사용자' 기준. 권한 없는 도구는 모델에게 아예 보여주지 않는다
    policies = load_tool_policies(session)
    blocked: list[dict] = []
    usable: list[str] = []
    for name in agent.tools:
        if name not in REGISTRY:
            continue
        reason = tool_denial_reason(user, policies[name])
        if reason:
            blocked.append({"tool": name, "reason": reason})
        else:
            usable.append(name)
    if blocked:
        audit.record(session, user, "tool.blocked", target_type="agent", target_id=agent.id, outcome="denied",
                     detail={"conversation_id": conversation.id, "blocked": blocked}, commit=False)
    tools = [REGISTRY[name] for name in usable]

    if conversation.title == "새 대화":
        conversation.title = user_text[:40]
    session.add(Message(conversation_id=conversation.id, role="user", content=user_text))
    session.commit()

    rows = session.scalars(
        select(Message).where(Message.conversation_id == conversation.id).order_by(Message.id)
    ).all()
    history = [m.to_openai() for m in rows]
    messages = ([{"role": "system", "content": agent.system_prompt}] if agent.system_prompt else []) + history

    params: dict = {"model": agent.model}
    if tools:
        params["tools"] = [t.to_openai() for t in tools]
    if agent.temperature is not None:
        params["temperature"] = agent.temperature
    if agent.reasoning_effort:
        params["reasoning_effort"] = agent.reasoning_effort

    steps: list[dict] = []
    usage = {"prompt_tokens": 0, "completion_tokens": 0}

    def finish(reply: str, outcome: str = "success", error: str | None = None) -> dict:
        if reply:
            session.add(Message(conversation_id=conversation.id, role="assistant", content=reply))
        audit.record(
            session, user, "chat", target_type="conversation", target_id=conversation.id, outcome=outcome,
            tokens=usage["prompt_tokens"] + usage["completion_tokens"],
            detail={"agent_id": agent.id, "model": agent.model, "tools_called": [s["tool"] for s in steps],
                    "tools_blocked": [b["tool"] for b in blocked], "pii_masked": pii_masked,
                    **({"error": error} if error else {})},
        )
        return {"reply": reply, "steps": steps, "usage": usage, "pii_masked": pii_masked, "blocked_tools": blocked}

    ctx_token = tool_context.set(ToolContext(user=user, session=session, agent_id=agent.id,
                                             conversation_id=conversation.id))
    try:
        client = get_client()
        for _ in range(MAX_AGENT_STEPS):
            resp = client.chat.completions.create(messages=messages, **params)
            if resp.usage:
                usage["prompt_tokens"] += resp.usage.prompt_tokens
                usage["completion_tokens"] += resp.usage.completion_tokens
            choice = resp.choices[0].message

            if not choice.tool_calls:
                return finish(choice.content or "")

            tool_calls = [tc.model_dump(exclude_none=True) for tc in choice.tool_calls]
            assistant_msg = {"role": "assistant", "content": choice.content, "tool_calls": tool_calls}
            messages.append(assistant_msg)
            session.add(Message(conversation_id=conversation.id, **assistant_msg))

            for tc in choice.tool_calls:
                name = tc.function.name
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args, result = {}, "ERROR: 인자가 올바른 JSON이 아닙니다"
                else:
                    if name in usable:
                        result = REGISTRY[name].run(args)
                    else:
                        # 모델이 목록에 없는 도구(권한 없음·미부착·지어낸 이름)를 호출해도 실행하지 않는다
                        result = f"ERROR: 이 도구를 사용할 권한이 없습니다: {name}. 사용자에게 권한이 없다고 안내하세요."
                        audit.record(session, user, "tool.denied", target_type="tool", target_id=name,
                                     outcome="denied", commit=False,
                                     detail={"agent_id": agent.id, "conversation_id": conversation.id})

                steps.append({"tool": name, "arguments": args, "result": result})
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})
                session.add(Message(conversation_id=conversation.id, role="tool", tool_call_id=tc.id, content=result))
            session.commit()

        return finish(f"(최대 실행 단계 {MAX_AGENT_STEPS}회를 초과해 중단했습니다)")
    except HTTPException:
        raise
    except Exception as e:
        session.rollback()
        finish("", outcome="error", error=f"{type(e).__name__}: {str(e)[:300]}")
        raise
    finally:
        tool_context.reset(ctx_token)
