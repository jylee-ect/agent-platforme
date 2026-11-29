"""에이전트 실행 루프: GPT 호출 → 도구 실행 → 결과 전달을 최종 답변이 나올 때까지 반복한다.

agent_events() 가 실행 과정을 이벤트로 내보내고, run_agent() 는 이벤트를 소비해 최종 결과만 돌려준다.
  start             : run_id, 제외된 도구
  delta             : 답변 글자 조각 (stream=True 일 때만)
  tool_start / end  : 도구 실행 시작 · 결과 요약
  approval_required : 승인을 기다리는 도구 호출 (대화가 멈춤)
  done              : 최종 결과 (run_agent 반환값과 같음)

실행 추적(run_traces): 실행 1회마다 모델 호출·도구 실행·승인 단계를 시간·토큰과 함께 남긴다.

승인이 필요한 도구(도구 권한의 requires_approval, 기본: 데이터를 바꾸는 도구)는 approval 모드에 따라 다룬다.
  ask   : 실행하지 않고 대화를 '승인 대기'로 멈춘다. 사용자가 승인하면 실행하고 이어서 답한다 (채팅)
  block : 모델에게 보여주지 않는다 (스케줄·멀티 에이전트 위임·쓰기 차단 웹훅 — 승인할 사람이 없음)
  allow : 승인 없이 실행한다 (쓰기 허용으로 만든 웹훅)

파일 만들기 도구(tools/file_tools.FILE_TOOLS)는 모든 에이전트에 자동으로 붙는다 (위임받은 에이전트 제외 — 멀티 에이전트에서는
오케스트레이터가 만든다). 만든 파일은 결과의 files 로 돌려준다.

주의: 스트리밍 응답은 이벤트마다 다른 스레드에서 재개될 수 있다. 그래서 tool_context 는 도구 1건을 실행하는
동안에만 설정하고 그 사이에 yield 하지 않는다.
"""
import json
import time
from functools import lru_cache

from fastapi import HTTPException
from openai import OpenAI
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .config import GPT_API_KEY, GPT_BASE_URL, MAX_AGENT_STEPS, PII_MASKING
from .context import ToolContext, tool_context
from .db import Agent, Conversation, Message, RunTrace, ToolApproval, User, utcnow
from .governance_store import effective_token_limit, load_tool_policies, tokens_used_today
from .guardrails import mask_pii
from .policy import tool_denial_reason
from .tools import REGISTRY
from .tools.file_tools import FILE_TOOLS

AUTO_TOOLS = FILE_TOOLS  # 에이전트에 붙이지 않아도 쓸 수 있는 도구 (도구 권한은 그대로 적용)

APPROVAL_MODES = ("ask", "block", "allow")
TRACE_PREVIEW_CHARS = 1500  # 실행 추적에 남기는 도구 결과 길이
APPROVAL_BLOCKED = "실행 전 사람 승인이 필요한 도구 (승인할 사람이 없는 실행에서는 제외)"
REJECTED_RESULT = "사용자가 이 도구 실행을 거부했습니다. 실행하지 말고, 거부되었다고 안내한 뒤 다른 방법이 필요한지 물어보세요."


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


def pending_approvals(session: Session, conversation_id: int) -> list[ToolApproval]:
    return list(session.scalars(select(ToolApproval).where(ToolApproval.conversation_id == conversation_id,
                                                           ToolApproval.status == "pending").order_by(ToolApproval.id)))


def approval_out(a: ToolApproval) -> dict:
    return {"id": a.id, "conversation_id": a.conversation_id, "tool": a.tool, "arguments": a.arguments,
            "status": a.status, "result_preview": a.result_preview}


def toolset(session: Session, agent: Agent, user: User, approval: str,
            auto_tools: bool = True) -> tuple[list[str], list[dict], set[str]]:
    """요청자 기준: (쓸 수 있는 도구, 제외된 도구와 사유, 그중 실행 전 승인을 받을 도구).
    auto_tools 면 자동 도구(파일 만들기)도 넣는다. 자동 도구는 권한이 없으면 제외 목록에 넣지 않고 조용히 뺀다."""
    policies = load_tool_policies(session)
    usable, blocked, needs_approval = [], [], set()
    auto = [n for n in AUTO_TOOLS if auto_tools and n not in agent.tools]
    for name in [*agent.tools, *auto]:
        if name in auto:
            if name in policies and not tool_denial_reason(user, policies[name]):
                if policies[name].requires_approval:  # 관리자가 승인 필요로 바꾼 경우도 다른 도구와 같은 규칙
                    if approval == "block":
                        continue
                    if approval == "ask":
                        needs_approval.add(name)
                usable.append(name)
            continue
        if name not in policies:
            # 커넥터가 중지·삭제되었거나 동기화에서 사라진 도구
            blocked.append({"tool": name, "reason": "현재 사용할 수 없는 도구 (커넥터 중지·삭제 등)"})
            continue
        reason = tool_denial_reason(user, policies[name])
        if not reason and policies[name].requires_approval:
            if approval == "block":
                reason = APPROVAL_BLOCKED
            elif approval == "ask":
                needs_approval.add(name)
        if reason:
            blocked.append({"tool": name, "reason": reason})
        else:
            usable.append(name)
    return usable, blocked, needs_approval


def execute_tool(session: Session, user: User, agent: Agent, conversation: Conversation, name: str, args: dict,
                 usable: list[str]) -> tuple[str, str]:
    """도구 1건 실행 → (결과, outcome: success | error | denied)."""
    if name not in usable:
        # 모델이 목록에 없는 도구(권한 없음·미부착·지어낸 이름)를 호출해도 실행하지 않는다
        audit.record(session, user, "tool.denied", target_type="tool", target_id=name, outcome="denied", commit=False,
                     detail={"agent_id": agent.id, "conversation_id": conversation.id})
        return f"ERROR: 이 도구를 사용할 권한이 없습니다: {name}. 사용자에게 권한이 없다고 안내하세요.", "denied"
    if agent.doc_collections and "collections" in (REGISTRY[name].parameters.get("properties") or {}):
        # 에이전트의 문서 범위는 모델이 바꿀 수 없게 고정 (열람 권한 자체는 데이터 플랫폼이 판단)
        args["collections"] = ",".join(agent.doc_collections)
    token = tool_context.set(ToolContext(user=user, session=session, agent_id=agent.id, conversation_id=conversation.id))
    try:
        result = REGISTRY[name].run(args)
    finally:
        tool_context.reset(token)
    return result, "error" if result.startswith("ERROR") else "success"


def file_ref(result: str) -> dict:
    """파일 도구 결과(JSON) → 화면에 보낼 파일 정보."""
    r = json.loads(result)
    return {"id": r["file_id"], "filename": r["filename"], "kind": r["kind"]}


def model_turn(client: OpenAI, messages: list[dict], params: dict, stream: bool):
    """모델 호출 1회 → (content, tool_calls(dict 목록), prompt_tokens, completion_tokens).
    stream 이면 답변 글자 조각을 delta 이벤트로 낸다 (yield from 으로 사용)."""
    if not stream:
        resp = client.chat.completions.create(messages=messages, **params)
        msg, u = resp.choices[0].message, resp.usage
        calls = [tc.model_dump(exclude_none=True) for tc in msg.tool_calls or []]
        return msg.content, calls, (u.prompt_tokens if u else 0), (u.completion_tokens if u else 0)
    parts: list[str] = []
    calls: dict[int, dict] = {}
    pt = ct = 0
    for chunk in client.chat.completions.create(messages=messages, stream=True,
                                                stream_options={"include_usage": True}, **params):
        if chunk.usage:
            pt, ct = chunk.usage.prompt_tokens, chunk.usage.completion_tokens
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        if delta.content:
            parts.append(delta.content)
            yield {"type": "delta", "text": delta.content}
        for tc in delta.tool_calls or []:  # 도구 호출은 조각으로 오므로 index 별로 이어 붙인다
            slot = calls.setdefault(tc.index, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
            if tc.id:
                slot["id"] = tc.id
            if tc.function and tc.function.name:
                slot["function"]["name"] += tc.function.name
            if tc.function and tc.function.arguments:
                slot["function"]["arguments"] += tc.function.arguments
    return ("".join(parts) or None), [calls[i] for i in sorted(calls)], pt, ct


def agent_events(session: Session, conversation: Conversation, user: User, user_text: str | None, *,
                 approval: str = "ask", stream: bool = False, source: str | None = None):
    """에이전트 실행 이벤트. user_text=None 이면 승인 처리 뒤 이어서 실행한다 (새 사용자 메시지 없음)."""
    agent: Agent = conversation.agent
    ensure_token_budget(session, user, "chat", agent_id=agent.id, conversation_id=conversation.id)
    if pending_approvals(session, conversation.id):
        raise HTTPException(409, "승인을 기다리는 도구 실행이 있습니다. 먼저 승인하거나 거부하세요")

    pii_masked: dict[str, int] = {}
    if user_text is not None and PII_MASKING:
        user_text, pii_masked = mask_pii(user_text)

    # 도구 권한은 '요청한 사용자' 기준. 권한 없는 도구는 모델에게 아예 보여주지 않는다
    # 파일 도구는 사람이 요청하는 경로에서만: 위임(오케스트레이터가 만듦)·웹훅(받을 사람이 없고, 외부 이벤트 내용이 파일을 만들게 하지 않음) 제외
    auto = (source or conversation.source) not in ("delegated", "webhook")
    usable, blocked, needs_approval = toolset(session, agent, user, approval, auto_tools=auto)
    if blocked:
        audit.record(session, user, "tool.blocked", target_type="agent", target_id=agent.id, outcome="denied",
                     detail={"conversation_id": conversation.id, "blocked": blocked}, commit=False)
    tools = [REGISTRY[name] for name in usable]

    if user_text is not None:
        if conversation.title == "새 대화":
            conversation.title = user_text[:40]
        session.add(Message(conversation_id=conversation.id, role="user", content=user_text))
    trace = RunTrace(kind="chat", source=source or conversation.source or "chat", user_id=user.id, agent_id=agent.id,
                     agent_name=agent.name, conversation_id=conversation.id, model=agent.model, events=[])
    session.add(trace)
    session.commit()

    rows = session.scalars(
        select(Message).where(Message.conversation_id == conversation.id).order_by(Message.id)
    ).all()
    history = [m.to_openai() for m in rows]
    system = agent.system_prompt or ""
    if agent.doc_collections:
        system += ("\n\n" if system else "") + (f"[문서 검색 범위] 문서는 데이터 플랫폼 컬렉션 "
                                                f"{', '.join(agent.doc_collections)} 에서만 검색된다.")
    messages = ([{"role": "system", "content": system}] if system else []) + history

    params: dict = {"model": agent.model}
    if tools:
        params["tools"] = [t.to_openai() for t in tools]
    if agent.temperature is not None:
        params["temperature"] = agent.temperature
    if agent.reasoning_effort:
        params["reasoning_effort"] = agent.reasoning_effort

    steps: list[dict] = []
    events: list[dict] = []
    files: list[dict] = []  # 이번 실행에서 만든 파일 (다운로드 버튼용)
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    started = time.monotonic()

    def save_trace(status: str, error: str | None = None) -> None:
        trace.events = list(events)  # 새 리스트를 대입해야 JSON 컬럼 변경이 저장된다
        trace.status, trace.error = status, error
        trace.prompt_tokens, trace.completion_tokens = usage["prompt_tokens"], usage["completion_tokens"]
        trace.elapsed_ms = int((time.monotonic() - started) * 1000)
        if status != "running":
            trace.finished_at = utcnow()

    def finish(reply: str, outcome: str = "success", error: str | None = None,
               waiting: list[ToolApproval] | None = None) -> dict:
        if reply:
            session.add(Message(conversation_id=conversation.id, role="assistant", content=reply, run_id=trace.id))
        save_trace("awaiting_approval" if waiting else "error" if outcome == "error" else "success", error)
        audit.record(
            session, user, "chat", target_type="conversation", target_id=conversation.id, outcome=outcome,
            tokens=usage["prompt_tokens"] + usage["completion_tokens"],
            detail={"agent_id": agent.id, "model": agent.model, "run_id": trace.id,
                    "tools_called": [s["tool"] for s in steps], "tools_blocked": [b["tool"] for b in blocked],
                    "pii_masked": pii_masked, **({"error": error} if error else {}),
                    **({"approvals_pending": [a.tool for a in waiting]} if waiting else {})},
        )
        return {"reply": reply, "steps": steps, "usage": usage, "pii_masked": pii_masked, "blocked_tools": blocked,
                "run_id": trace.id, "status": "awaiting_approval" if waiting else "success",
                "pending_approvals": [approval_out(a) for a in waiting or []], "files": files}

    yield {"type": "start", "run_id": trace.id, "conversation_id": conversation.id, "blocked_tools": blocked,
           "pii_masked": pii_masked}
    try:
        client = get_client()
        for round_no in range(1, MAX_AGENT_STEPS + 1):
            t0 = time.monotonic()
            content, tool_calls, pt, ct = yield from model_turn(client, messages, params, stream)
            usage["prompt_tokens"] += pt
            usage["completion_tokens"] += ct
            events.append({"kind": "llm", "round": round_no, "elapsed_ms": int((time.monotonic() - t0) * 1000),
                           "prompt_tokens": pt, "completion_tokens": ct,
                           "tool_calls": [tc["function"]["name"] for tc in tool_calls]})

            if not tool_calls:
                yield {"type": "done", **finish(content or "")}
                return

            assistant_msg = {"role": "assistant", "content": content, "tool_calls": tool_calls}
            messages.append(assistant_msg)
            session.add(Message(conversation_id=conversation.id, **assistant_msg))

            waiting: list[ToolApproval] = []
            for tc in tool_calls:
                name = tc["function"]["name"]
                try:
                    args = json.loads(tc["function"]["arguments"] or "{}")
                except json.JSONDecodeError:
                    args = None
                if not isinstance(args, dict):
                    args, ms = {}, 0
                    result, outcome = "ERROR: 인자가 올바른 JSON 객체가 아닙니다", "error"
                elif name in needs_approval:
                    # 실행하지 않고 승인 대기. 결과(tool 메시지)는 승인·거부 후에 붙인다
                    waiting.append(ToolApproval(conversation_id=conversation.id, user_id=user.id, agent_id=agent.id,
                                                run_id=trace.id, tool_call_id=tc["id"], tool=name, arguments=args))
                    continue
                else:
                    yield {"type": "tool_start", "tool": name, "arguments": args}
                    t1 = time.monotonic()
                    result, outcome = execute_tool(session, user, agent, conversation, name, args, usable)
                    ms = int((time.monotonic() - t1) * 1000)
                    ref = file_ref(result) if name in FILE_TOOLS and outcome == "success" else None
                    if ref:
                        files.append(ref)
                    yield {"type": "tool_end", "tool": name, "outcome": outcome, "elapsed_ms": ms,
                           "result_preview": result[:300], **({"file": ref} if ref else {})}
                events.append({"kind": "tool", "tool": name, "arguments": args, "outcome": outcome, "elapsed_ms": ms,
                               "result_preview": result[:TRACE_PREVIEW_CHARS]})
                steps.append({"tool": name, "arguments": args, "result": result})
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": result})
                session.add(Message(conversation_id=conversation.id, role="tool", tool_call_id=tc["id"], content=result))

            if waiting:
                session.add_all(waiting)
                session.flush()
                events.extend({"kind": "approval", "approval_id": a.id, "tool": a.tool, "arguments": a.arguments,
                               "status": "pending"} for a in waiting)
                result = finish("", waiting=waiting)
                yield {"type": "approval_required", "approvals": result["pending_approvals"]}
                yield {"type": "done", **result}
                return
            save_trace("running")
            session.commit()

        yield {"type": "done", **finish(f"(최대 실행 단계 {MAX_AGENT_STEPS}회를 초과해 중단했습니다)")}
    except GeneratorExit:  # 스트리밍 중 연결이 끊김 → 추적에만 남긴다 (이미 실행한 도구 결과는 대화에 저장됨)
        session.rollback()
        try:
            save_trace("error", "응답을 받던 연결이 끊어져 중단됨")
            # 중단해도 그때까지 쓴 토큰은 일일 한도·사용량에 잡히게 감사 기록을 남긴다 (끝나지 않은 모델 호출의 토큰은 알 수 없어 빠진다)
            audit.record(
                session, user, "chat", target_type="conversation", target_id=conversation.id, outcome="error",
                tokens=usage["prompt_tokens"] + usage["completion_tokens"],
                detail={"agent_id": agent.id, "model": agent.model, "run_id": trace.id,
                        "tools_called": [s["tool"] for s in steps], "error": "응답을 받던 연결이 끊어져 중단됨"},
            )
        except Exception:  # 기록에 실패해도 세션이 트랜잭션(잠금)을 쥔 채 남지 않게 한다
            session.rollback()
        raise
    except Exception as e:
        session.rollback()
        detail = e.detail if isinstance(e, HTTPException) else f"{type(e).__name__}: {str(e)[:300]}"
        finish("", outcome="error", error=str(detail))
        raise


def run_agent(session: Session, conversation: Conversation, user: User, user_text: str | None, *,
              approval: str = "ask", source: str | None = None) -> dict:
    """agent_events 를 끝까지 실행하고 최종 결과만 돌려준다 (스트리밍 없음)."""
    result: dict = {}
    for event in agent_events(session, conversation, user, user_text, approval=approval, source=source):
        if event["type"] == "done":
            result = {k: v for k, v in event.items() if k != "type"}
    return result


def decide_approval(session: Session, conversation: Conversation, user: User, approval_id: int,
                    approve: bool) -> ToolApproval:
    """승인 대기 도구 호출 1건을 승인(실행) 또는 거부한다. 결과는 대화에 tool 메시지로 붙는다."""
    a = session.get(ToolApproval, approval_id)
    if a is None or a.conversation_id != conversation.id or a.user_id != user.id:
        raise HTTPException(404, f"승인 요청 {approval_id} 를 찾을 수 없습니다")
    if a.status != "pending":
        raise HTTPException(409, f"이미 처리된 승인 요청입니다 ({a.status})")
    agent = conversation.agent
    t0 = time.monotonic()
    if approve:
        # 승인 시점에 권한을 다시 확인한다 (그사이 도구가 중지되거나 권한이 바뀌었을 수 있음). 승인은 사람이 방금 했다
        usable, _, _ = toolset(session, agent, user, "allow")
        result, outcome = execute_tool(session, user, agent, conversation, a.tool, dict(a.arguments), usable)
    else:
        result, outcome = REJECTED_RESULT, "rejected"
    a.status, a.decided_at, a.result_preview = ("approved" if approve else "rejected"), utcnow(), result[:TRACE_PREVIEW_CHARS]
    session.add(Message(conversation_id=conversation.id, role="tool", tool_call_id=a.tool_call_id, content=result))
    trace = session.get(RunTrace, a.run_id) if a.run_id else None
    if trace:
        trace.events = [*(trace.events or []), {"kind": "approval", "approval_id": a.id, "tool": a.tool,
                                                "status": a.status, "outcome": outcome, "result_preview": a.result_preview,
                                                "elapsed_ms": int((time.monotonic() - t0) * 1000)}]
        session.flush()
        if not pending_approvals(session, conversation.id):
            trace.status = "success"
    audit.record(session, user, "tool.approval", target_type="tool", target_id=a.tool,
                 outcome="success" if approve else "denied",
                 detail={"approval_id": a.id, "decision": a.status, "result": outcome, "agent_id": a.agent_id,
                         "conversation_id": conversation.id})
    return a
