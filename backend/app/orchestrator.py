"""단일 에이전트 라우팅: 요청을 보고 '이 사용자가 쓸 수 있는' 에이전트 중 가장 알맞은 1개를 골라 실행한다.

기본 실행 경로는 멀티 에이전트(multi_agent.py)이고, 이 모듈은 후보 목록(router_candidates)을 제공하며
/route API(에이전트 1개로 충분한 외부 연동용)와 '에이전트 지정 실행'에 쓰인다.
후보는 요청자가 볼 수 있는 에이전트이고, 각 후보에 대해 요청자가 실제로 쓸 수 있는 도구와 제외되는 도구를
함께 보여준다. 그래서 권한 밖 데이터가 필요한 요청은 그 데이터 도구를 가진 에이전트로 보내지 않는다.
"""
import json
import re

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .config import PII_MASKING, ROUTER_MAX_CANDIDATES, ROUTER_MODEL, ROUTER_REASONING_EFFORT
from .db import Agent, Conversation, User
from .governance_store import load_tool_policies
from .guardrails import mask_pii
from .policy import can_view_agent, tool_denial_reason
from .runtime import ensure_token_budget, get_client, run_agent
from .tools import REGISTRY

ROUTER_PROMPT = """너는 사내 AI 에이전트 플랫폼의 라우터다. 사용자 요청을 가장 잘 처리할 에이전트 1개를 고른다.

판단 기준:
1. 에이전트 설명과 '이 사용자가 쓸 수 있는 도구'가 요청과 맞는지
2. 요청에 필요한 데이터 도구가 '이 사용자에게 제외되는 도구'에만 있으면 그 에이전트는 고르지 마라 (권한이 없어 데이터를 얻을 수 없다)
3. 맞는 에이전트가 없으면 agent_id 0 을 고른다. 억지로 고르지 마라
reason 에는 고른 이유를 한국어 한두 문장으로 쓴다."""


def router_candidates(session: Session, user: User, message: str = "", agent_filter=None) -> list[dict]:
    """요청자가 볼 수 있는 에이전트와, 각 에이전트에서 요청자가 쓸 수 있는/없는 도구.

    agent_filter(agent) -> bool: 후보를 더 좁힌다 (MCP 경로: MCP 공개가 승인된 에이전트만).
    """
    policies = load_tool_policies(session)
    result = []
    for agent in session.scalars(select(Agent).order_by(Agent.id)):
        if not can_view_agent(user, agent) or (agent_filter is not None and not agent_filter(agent)):
            continue
        usable, blocked = [], []
        for name in agent.tools:
            if name in policies:
                (blocked if tool_denial_reason(user, policies[name]) else usable).append(name)
        result.append({"agent": agent, "usable_tools": usable, "blocked_tools": blocked})
    if len(result) > ROUTER_MAX_CANDIDATES:
        # 후보가 많으면 요청과 겹치는 단어 수로 먼저 추린다 (모델 입력 비용·혼동 감소)
        words = {w for w in re.findall(r"[\w가-힣]{2,}", message.lower())}
        def score(c):
            text = f"{c['agent'].name} {c['agent'].description} {' '.join(c['usable_tools'])}".lower()
            return sum(w in text for w in words)
        result = sorted(result, key=score, reverse=True)[:ROUTER_MAX_CANDIDATES]
    return result


def describe_candidate(c: dict) -> str:
    a = c["agent"]
    usable = "; ".join(f"{n}({REGISTRY[n].description if n in REGISTRY else ''})" for n in c["usable_tools"]) or "없음"
    line = f"- agent_id={a.id} | {a.name} | 설명: {a.description or '없음'} | 이 사용자가 쓸 수 있는 도구: {usable}"
    if c["blocked_tools"]:
        line += f" | 이 사용자에게 제외되는 도구(권한 없음): {', '.join(c['blocked_tools'])}"
    return line


def choose_agent(session: Session, user: User, message: str, source: str = "route") -> dict:
    """에이전트 1개를 고른다. 토큰은 사용자 한도에 포함되고 감사 로그(route)에 남는다."""
    candidates = router_candidates(session, user, message)
    base = {"candidates": [{"id": c["agent"].id, "name": c["agent"].name, "blocked_tools": c["blocked_tools"]}
                           for c in candidates], "tokens": 0}
    if not candidates:
        return {**base, "agent": None, "confidence": 0.0, "reason": "사용할 수 있는 에이전트가 없습니다"}

    ids = [c["agent"].id for c in candidates]
    select_tool = {
        "type": "function",
        "function": {
            "name": "select_agent",
            "description": "요청을 처리할 에이전트를 고른다",
            "parameters": {
                "type": "object",
                "properties": {
                    "agent_id": {"type": "integer", "enum": [0, *ids], "description": "0 = 적합한 에이전트 없음"},
                    "confidence": {"type": "number", "description": "0~1"},
                    "reason": {"type": "string"},
                },
                "required": ["agent_id", "confidence", "reason"],
            },
        },
    }
    params = {"reasoning_effort": ROUTER_REASONING_EFFORT} if ROUTER_REASONING_EFFORT else {}
    resp = get_client().chat.completions.create(
        model=ROUTER_MODEL,
        messages=[
            {"role": "system", "content": ROUTER_PROMPT},
            {"role": "user", "content": "에이전트 후보:\n" + "\n".join(describe_candidate(c) for c in candidates)
                                        + f"\n\n사용자({user.department or '부서 없음'}) 요청:\n{message}"},
        ],
        tools=[select_tool],
        tool_choice={"type": "function", "function": {"name": "select_agent"}},
        **params,
    )
    tokens = (resp.usage.prompt_tokens + resp.usage.completion_tokens) if resp.usage else 0
    try:
        args = json.loads(resp.choices[0].message.tool_calls[0].function.arguments)
    except (TypeError, IndexError, json.JSONDecodeError):
        args = {"agent_id": 0, "confidence": 0, "reason": "라우터 응답을 해석하지 못했습니다"}
    chosen = next((c["agent"] for c in candidates if c["agent"].id == args.get("agent_id")), None)
    decision = {**base, "agent": chosen, "tokens": tokens, "reason": str(args.get("reason", "")),
                "confidence": max(0.0, min(1.0, float(args.get("confidence") or 0)))}
    audit.record(session, user, "route", target_type="agent", target_id=chosen.id if chosen else None,
                 outcome="success", tokens=tokens,
                 detail={"source": source, "chosen_agent_id": chosen.id if chosen else None,
                         "chosen_agent": chosen.name if chosen else None, "confidence": decision["confidence"],
                         "reason": decision["reason"], "candidates": len(candidates)})
    return decision


def route_and_run(session: Session, user: User, message: str, *, agent_id: int | None = None,
                  dry_run: bool = False, source: str = "route", title: str | None = None,
                  approval: str = "ask") -> dict:
    """에이전트를 고르고(agent_id 를 주면 그 에이전트) 새 대화에서 실행한다.
    approval=ask 면 승인이 필요한 도구 호출에서 대화가 멈추고(chat.status=awaiting_approval), 대화 승인 API 로 이어간다."""
    if PII_MASKING:
        message, _ = mask_pii(message)  # 라우터에게도 개인정보를 보내지 않는다

    if agent_id is not None:
        agent = session.get(Agent, agent_id)
        if agent is None or not can_view_agent(user, agent):
            raise HTTPException(404, f"Agent {agent_id} 를 찾을 수 없습니다")
        decision = {"agent": agent, "confidence": 1.0, "reason": "지정된 에이전트", "candidates": [], "tokens": 0}
        routed = False
    else:
        ensure_token_budget(session, user, "route", source=source)
        decision = choose_agent(session, user, message, source)
        routed = True

    result = {"routed": routed, "agent": decision["agent"], "confidence": decision["confidence"],
              "reason": decision["reason"], "candidates": decision["candidates"],
              "route_tokens": decision["tokens"], "conversation_id": None, "chat": None}
    if decision["agent"] is None or dry_run:
        return result

    conv = Conversation(agent_id=decision["agent"].id, user_id=user.id, source=source, title=title or "새 대화")
    session.add(conv)
    session.commit()
    result["conversation_id"] = conv.id
    result["chat"] = run_agent(session, conv, user, message, approval=approval, source=source)
    return result
