from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit
from ..db import Agent, AuditLog, RunTrace, Schedule, ScheduleRun, ToolApproval, User, get_session
from ..governance_store import (
    TOKEN_ACTIONS,
    default_token_limit,
    effective_token_limit,
    load_tool_policies,
    save_tool_policy,
    set_setting,
    set_user_override,
    today_start_utc,
    tokens_used_today,
    user_overrides,
)
from ..policy import SEE_ALL_ROLES, can_view_agent, is_security, tool_denial_reason
from ..schemas import (
    AuditLogOut,
    SettingsOut,
    SettingsUpdate,
    ToolOverrideUpdate,
    ToolPolicyOut,
    ToolPolicyUpdate,
    UsageOut,
    UserAgentAccess,
    UserOut,
    UserPermissions,
    UserToolPermission,
)
from ..security import require_roles
from ..tools import REGISTRY
from .common import get_or_404

router = APIRouter(tags=["governance"])
admin_only = require_roles("admin")
viewers = require_roles(*SEE_ALL_ROLES)  # 조회는 보안 담당자도, 변경은 관리자만


# ---------- 감사 로그 · 사용량 ----------

@router.get("/audit-logs", response_model=list[AuditLogOut], summary="감사 로그 조회 (최신순). 관리자·보안 담당자")
def list_audit_logs(
    user_id: int | None = None,
    action: str | None = Query(None, description="예: chat, orchestrate, connector.call, tool.blocked"),
    outcome: str | None = Query(None, description="success | denied | error"),
    limit: int = Query(100, ge=1, le=1000),
    _: User = Depends(viewers),
    session: Session = Depends(get_session),
):
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if user_id is not None:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if outcome:
        stmt = stmt.where(AuditLog.outcome == outcome)
    return session.scalars(stmt).all()


@router.get("/usage", response_model=list[UsageOut], summary="사용자별 채팅 요청 수·토큰 사용량")
def usage(days: int = Query(1, ge=1, le=90, description="최근 N일 (1 = 오늘)"),
          _: User = Depends(viewers), session: Session = Depends(get_session)):
    since = today_start_utc() - timedelta(days=days - 1)
    rows = session.execute(
        select(AuditLog.user_id, AuditLog.action, func.count(), func.coalesce(func.sum(AuditLog.tokens), 0))
        .where(AuditLog.action.in_(TOKEN_ACTIONS), AuditLog.outcome != "denied", AuditLog.created_at >= since)
        .group_by(AuditLog.user_id, AuditLog.action)
    ).all()
    used: dict[int, list[int]] = {}
    for user_id, action, count, tokens in rows:
        u = used.setdefault(user_id, [0, 0])
        u[0] += count if action == "chat" else 0  # 요청 수 = 채팅 실행 수
        u[1] += tokens  # 토큰 = 채팅 + 자동 라우팅 판단
    # 사용 기록이 없는 사용자도 한도와 함께 보여준다
    result = []
    for u in session.scalars(select(User).order_by(User.id)):
        requests, tokens = used.get(u.id, (0, 0))
        result.append(UsageOut(user_id=u.id, username=u.username, department=u.department, requests=requests,
                               tokens=tokens, effective_token_limit=effective_token_limit(session, u)[0]))
    return sorted(result, key=lambda r: -r.tokens)


# ---------- 도구 권한 ----------

def _policy_out(p) -> ToolPolicyOut:
    t = REGISTRY.get(p.name)
    return ToolPolicyOut(name=p.name, description=t.description if t else "", source=t.source if t else "builtin", risk=p.risk,
                         allowed_roles=p.allowed_roles, allowed_departments=p.allowed_departments, enabled=p.enabled,
                         requires_approval=p.requires_approval)


@router.get("/tool-policies", response_model=list[ToolPolicyOut], summary="도구별 사용 권한")
def list_tool_policies(_: User = Depends(viewers), session: Session = Depends(get_session)):
    return [_policy_out(p) for p in load_tool_policies(session).values()]


@router.patch("/tool-policies/{name}", response_model=ToolPolicyOut,
              summary="도구 사용 권한 변경 (빈 목록·null = 제한 없음, enabled=false = 전사 사용 중지)")
def update_tool_policy(name: str, body: ToolPolicyUpdate, admin: User = Depends(admin_only),
                       session: Session = Depends(get_session)):
    if name not in REGISTRY:
        raise HTTPException(404, f"도구 {name} 이(가) 없습니다")
    before = _policy_out(load_tool_policies(session)[name]).model_dump()
    changes = body.model_dump(exclude_unset=True)
    save_tool_policy(session, name, changes, admin)
    session.flush()
    after = _policy_out(load_tool_policies(session)[name])
    audit.record(session, admin, "tool_policy.update", target_type="tool", target_id=name,
                 detail={"before": {k: before[k] for k in changes}, "after": {k: getattr(after, k) for k in changes}})
    return after


# ---------- 플랫폼 설정 ----------

@router.get("/settings", response_model=SettingsOut)
def get_settings(_: User = Depends(viewers), session: Session = Depends(get_session)):
    return SettingsOut(daily_token_limit=default_token_limit(session))


@router.patch("/settings", response_model=SettingsOut, summary="전체 기본 일일 토큰 한도 변경")
def update_settings(body: SettingsUpdate, admin: User = Depends(admin_only), session: Session = Depends(get_session)):
    before = default_token_limit(session)
    set_setting(session, "daily_token_limit", body.daily_token_limit)
    audit.record(session, admin, "setting.update", target_type="setting", target_id="daily_token_limit",
                 detail={"before": before, "after": body.daily_token_limit})
    return SettingsOut(daily_token_limit=body.daily_token_limit)


# ---------- 개인별 권한 ----------

def _access_via(user: User, agent: Agent) -> str:
    if agent.owner_id == user.id:
        return "소유"
    if (agent.visibility or "private") == "public":
        return "전체 공개"
    if user.username in (agent.shared_users or []):
        return "개인 공유"
    if agent.visibility == "department":
        return "부서 공개"
    return "보안 담당자 권한" if is_security(user) else "관리자 권한"


@router.get("/users/{user_id}/permissions", response_model=UserPermissions,
            summary="사용자 1명에게 실제 적용되는 도구 권한·토큰 한도·볼 수 있는 에이전트")
def user_permissions(user_id: int, _: User = Depends(viewers), session: Session = Depends(get_session)):
    target = get_or_404(session, User, user_id)
    policies = load_tool_policies(session)
    overrides = user_overrides(session, target.id)
    tools = []
    for name, p in policies.items():
        reason = tool_denial_reason(target, p)
        tools.append(UserToolPermission(
            name=name, description=REGISTRY[name].description if name in REGISTRY else "", override=overrides.get(name),
            policy_scope={"allowed_roles": p.allowed_roles, "allowed_departments": p.allowed_departments,
                          "enabled": p.enabled},
            can_use=reason is None, denial_reason=reason))
    agents = [UserAgentAccess(id=a.id, name=a.name, visibility=a.visibility or "private", via=_access_via(target, a))
              for a in session.scalars(select(Agent).order_by(Agent.id)) if can_view_agent(target, a)]
    limit, source = effective_token_limit(session, target)
    return UserPermissions(user=UserOut.model_validate(target), tokens_today=tokens_used_today(session, target),
                           effective_token_limit=limit, token_limit_source=source, tools=tools, agents=agents)


@router.put("/users/{user_id}/tool-overrides/{tool_name}", response_model=UserToolPermission,
            summary="개인별 도구 권한 (allow·deny 는 역할·부서 규칙보다 우선, null = 해제). 도구 사용 중지가 항상 최우선")
def put_tool_override(user_id: int, tool_name: str, body: ToolOverrideUpdate, admin: User = Depends(admin_only),
                      session: Session = Depends(get_session)):
    target = get_or_404(session, User, user_id)
    if tool_name not in REGISTRY:
        raise HTTPException(404, f"도구 {tool_name} 이(가) 없습니다")
    before = user_overrides(session, target.id).get(tool_name)
    set_user_override(session, target.id, tool_name, body.effect, admin)
    session.flush()
    p = load_tool_policies(session)[tool_name]
    reason = tool_denial_reason(target, p)
    audit.record(session, admin, "tool_override.update", target_type="user", target_id=target.id,
                 detail={"username": target.username, "tool": tool_name, "before": before, "after": body.effect})
    return UserToolPermission(name=tool_name, description=REGISTRY[tool_name].description, override=body.effect,
                              policy_scope={"allowed_roles": p.allowed_roles,
                                            "allowed_departments": p.allowed_departments, "enabled": p.enabled},
                              can_use=reason is None, denial_reason=reason)


# ---------- 대시보드 ----------

def _local_date(dt: datetime) -> str:
    return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt).astimezone().date().isoformat()


@router.get("/dashboard", summary="관리자 대시보드 집계 (최근 N일, 서버 현지 날짜 기준)")
def dashboard(days: int = Query(14, ge=1, le=90), _: User = Depends(viewers), session: Session = Depends(get_session)):
    start = today_start_utc() - timedelta(days=days - 1)
    today = datetime.now().astimezone().date()
    dates = [(today - timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]
    users = {u.id: u for u in session.scalars(select(User))}
    agents = {a.id: a for a in session.scalars(select(Agent))}

    daily = {d: {"date": d, "chats": 0, "tokens": 0, "routes": 0, "denied": 0, "errors": 0} for d in dates}
    by_dept: dict[str, dict] = defaultdict(lambda: {"tokens": 0, "chats": 0})
    by_agent: dict[int, dict] = defaultdict(lambda: {"tokens": 0, "chats": 0})
    by_user: dict[int, dict] = defaultdict(lambda: {"tokens": 0, "chats": 0, "tokens_today": 0})
    denied, routing, errors = Counter(), Counter(), []

    logs = session.execute(
        select(AuditLog.created_at, AuditLog.user_id, AuditLog.username, AuditLog.action, AuditLog.outcome,
               AuditLog.tokens, AuditLog.detail).where(AuditLog.created_at >= start).order_by(AuditLog.id)
    ).all()
    for created, uid, uname, action, outcome, tokens, detail in logs:
        d, detail, tokens = _local_date(created), detail or {}, tokens or 0
        bucket = daily.get(d)
        if bucket is None:
            continue
        if action in TOKEN_ACTIONS and outcome != "denied":
            bucket["tokens"] += tokens
            by_user[uid]["tokens"] += tokens
            by_user[uid]["tokens_today"] += tokens if d == dates[-1] else 0
            dept = users[uid].department if uid in users else "(삭제된 사용자)"
            by_dept[dept or "(부서 없음)"]["tokens"] += tokens
        if action == "chat" and outcome == "success":
            bucket["chats"] += 1
            by_user[uid]["chats"] += 1
            by_dept[(users[uid].department if uid in users else "(삭제된 사용자)") or "(부서 없음)"]["chats"] += 1
            aid = detail.get("agent_id")
            by_agent[aid]["chats"] += 1
            by_agent[aid]["tokens"] += tokens
        if action == "route":
            bucket["routes"] += 1
            routing[detail.get("chosen_agent") or "(적합한 에이전트 없음)"] += 1
        if action == "orchestrate" and outcome == "success":
            # 멀티 에이전트: 요청 1건에 참여한 에이전트마다 1회
            bucket["routes"] += 1
            for name in detail.get("agents") or ["(에이전트 없이 답변)"]:
                routing[name] += 1
        if outcome == "denied":
            bucket["denied"] += 1
            denied[action] += 1
        if outcome == "error":
            bucket["errors"] += 1
            errors.append({"time": as_local_str(created), "username": uname, "action": action,
                           "error": str(detail.get("error") or detail.get("status") or "")[:200]})

    t = daily[dates[-1]]
    runs_today = session.execute(
        select(ScheduleRun.status, func.count()).where(ScheduleRun.started_at >= today_start_utc())
        .group_by(ScheduleRun.status)).all()
    runs_today = dict(runs_today)
    near_limit = []
    for u in users.values():
        limit, _src = effective_token_limit(session, u)
        used = by_user[u.id]["tokens_today"] if u.id in by_user else 0
        if limit and used >= limit * 0.8:
            near_limit.append({"username": u.username, "department": u.department, "tokens_today": used, "limit": limit})

    # 답변 피드백 (기간 내): 에이전트별 👍/👎. 멀티 에이전트 답변은 '멀티 에이전트'로 묶는다
    feedback: dict[str, dict] = defaultdict(lambda: {"up": 0, "down": 0})
    for kind, aid, name, rating in session.execute(
            select(RunTrace.kind, RunTrace.agent_id, RunTrace.agent_name, RunTrace.rating)
            .where(RunTrace.rating.is_not(None), RunTrace.feedback_at >= start)):
        key = "멀티 에이전트" if kind == "orchestrate" else (agents[aid].name if aid in agents else name or "(삭제된 에이전트)")
        feedback[key]["up" if rating > 0 else "down"] += 1

    return {
        "days": days,
        "kpis": {
            "active_users": sum(u.is_active for u in users.values()),
            "users": len(users),
            "agents": len(agents),
            "public_agents": sum((a.visibility or "private") == "public" for a in agents.values()),
            "chats_today": t["chats"], "tokens_today": t["tokens"], "routes_today": t["routes"],
            "routes_no_agent_today": sum(1 for c, uid, un, a, o, tk, dt in logs if _local_date(c) == dates[-1] and (
                (a == "route" and not (dt or {}).get("chosen_agent_id"))
                or (a == "orchestrate" and o == "success" and not (dt or {}).get("agents")))),
            "denied_today": t["denied"], "errors_today": t["errors"],
            "active_users_today": sum(1 for v in by_user.values() if v["tokens_today"]),
            "schedules_enabled": session.scalar(select(func.count()).select_from(Schedule).where(Schedule.enabled.is_(True))),
            "schedule_runs_today": sum(runs_today.values()),
            "schedule_failed_today": runs_today.get("failed", 0) + runs_today.get("skipped", 0),
            "users_near_limit": len(near_limit),
            "feedback_up": sum(v["up"] for v in feedback.values()),
            "feedback_down": sum(v["down"] for v in feedback.values()),
            "approvals_pending": session.scalar(select(func.count()).select_from(ToolApproval)
                                                .where(ToolApproval.status == "pending")),
        },
        "feedback_by_agent": sorted(({"agent": k, **v} for k, v in feedback.items()), key=lambda r: -(r["up"] + r["down"])),
        "daily": list(daily.values()),
        "by_department": sorted(({"department": k, **v} for k, v in by_dept.items()), key=lambda r: -r["tokens"]),
        "top_agents": sorted(({"agent_id": k, "name": agents[k].name if k in agents else "(삭제된 에이전트)", **v}
                              for k, v in by_agent.items()), key=lambda r: -r["chats"])[:10],
        "top_users": sorted(({"username": users[k].username if k in users else "(삭제)",
                              "department": users[k].department if k in users else "", **v}
                             for k, v in by_user.items() if k is not None), key=lambda r: -r["tokens"])[:10],
        "denied_by_action": [{"action": k, "count": v} for k, v in denied.most_common()],
        "routing": [{"agent": k, "count": v} for k, v in routing.most_common()],
        "near_limit": near_limit,
        "recent_errors": errors[-10:][::-1],
    }


def as_local_str(dt: datetime) -> str:
    return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt).astimezone().strftime("%Y-%m-%d %H:%M")
