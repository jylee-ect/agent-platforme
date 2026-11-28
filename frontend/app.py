import importlib
import json

import streamlit as st

import api
import ui_common
from views import connectors, dashboard, data_platform, documents, multi_agent, permissions, schedules, webhooks

# Streamlit 은 app.py 만 다시 실행하고 import 한 모듈은 캐시된 옛 버전을 쓴다.
# 직접 만든 모듈 수정이 바로 반영되도록 매번 다시 읽는다 (api → ui_common → 화면 모듈 순서)
api = importlib.reload(api)
ui_common = importlib.reload(ui_common)
for _view in (connectors, dashboard, data_platform, documents, multi_agent, permissions, schedules, webhooks):
    importlib.reload(_view)

from ui_common import (  # noqa: E402
    RISK_LABELS, ROLE_LABELS, VISIBILITY_LABELS, render_messages, scope_label, show_error, show_stream,
)

st.set_page_config(page_title="Agent Platform", page_icon="🤖", layout="wide")


# ---------- 로그인 ----------

# 백엔드 /auth/personas 를 읽지 못할 때 쓰는 기본 목록 (backend/app/security.py 의 PERSONAS 와 같게 유지)
DEV_PERSONAS = [
    {"username": "admin", "display_name": "관리자", "role": "admin", "department": "플랫폼팀"},
    {"username": "admin2", "display_name": "관리자2 (승인 담당)", "role": "admin", "department": "플랫폼팀"},
    {"username": "user_a", "display_name": "사용자 (부서A 제작자)", "role": "builder", "department": "부서A"},
    {"username": "user_a2", "display_name": "같은 부서 사용자", "role": "user", "department": "부서A"},
    {"username": "user_b", "display_name": "다른 부서 사용자", "role": "user", "department": "부서B"},
]


def reset_user_state(**new):
    for k in ("conv_id", "notice", "username", "api_key"):
        st.session_state.pop(k, None)
    st.session_state.update(new)


def login(defaults: dict) -> dict | None:
    """mock 모드: 권한(테스트 사용자) 선택 / api_key 모드: 키 입력. 로그인되면 /me 결과를 반환한다."""
    if defaults.get("auth_mode") == "mock":
        try:
            people = {p["username"]: p for p in api.personas()}
        except api.ApiError:
            people = {p["username"]: p for p in DEV_PERSONAS}
        names = list(people)
        current = st.session_state.get("username")
        picked = st.radio(
            "🔐 개발계 MOCK 로그인 — 권한 선택", names, index=names.index(current) if current in names else None,
            format_func=lambda n: f"{people[n]['display_name']} ({ROLE_LABELS.get(people[n]['role'])} · {people[n]['department'] or '-'})",
        )
        st.caption("⚠️ 개발계 전용: 비밀번호 없이 권한을 골라 들어갑니다 (운영 전 SSO 로 교체)")
        if picked != current:
            reset_user_state(username=picked)  # 사용자를 바꾸면 이전 사용자의 대화 선택 상태를 지운다
            st.rerun()
        if not picked:
            return None
        api.set_identity(username=picked)
    else:
        key = st.session_state.get("api_key")
        if not key:
            with st.form("login"):
                key = st.text_input("API 키", type="password")
                if st.form_submit_button("로그인", type="primary", width="stretch") and key.strip():
                    reset_user_state(api_key=key.strip())
                    st.rerun()
            return None
        api.set_identity(api_key=key)
    try:
        return api.me()
    except api.ApiError as e:
        st.error(str(e))
        if e.status == 401:
            reset_user_state()
        return None


# ---------- 에이전트 ----------

EFFORT_OPTIONS = ["", "none", "low", "medium", "high", "xhigh"]


def agent_form(key: str, tools: list[dict], defaults: dict, people: dict, collections: dict, agent: dict | None = None):
    """에이전트 생성/수정 폼. 제출되면 입력값 dict, 아니면 None 을 반환한다."""
    agent = agent or {}
    effort = (agent["reasoning_effort"] if "reasoning_effort" in agent else defaults["default_reasoning_effort"]) or ""
    effort_options = EFFORT_OPTIONS if effort in EFFORT_OPTIONS else EFFORT_OPTIONS + [effort]
    info = {t["name"]: t for t in tools}
    # 붙일 권한이 있는 도구 + 이미 붙어 있는 도구(관리자가 붙인 도구 등)만 선택지로 보여준다
    tool_options = [t["name"] for t in tools if t["can_attach"] or t["name"] in agent.get("tools", [])]
    with st.form(key):
        name = st.text_input("이름", agent.get("name", ""))
        description = st.text_input("설명 (목적·사용 대상)", agent.get("description", ""),
                                    help="자동 라우팅이 이 설명을 보고 에이전트를 고릅니다. 무엇을 하는 에이전트인지 구체적으로 적으세요.")
        system_prompt = st.text_area(
            "시스템 프롬프트 (역할·말투·규칙)",
            agent.get("system_prompt", ""),
            height=160,
            placeholder="예) 너는 회사 표준 문서를 근거로 답하는 규정 안내 담당자다. 문서 검색 도구로 확인하고 근거 문서 ID 를 밝힌다.",
        )
        col1, col2, col3, col4 = st.columns(4)
        model = col1.text_input("모델", agent.get("model") or defaults["default_model"])
        reasoning_effort = col2.selectbox(
            "reasoning_effort",
            effort_options,
            index=effort_options.index(effort),
            format_func=lambda v: v or "(보내지 않음)",
            help="gpt-6 계열에서 도구를 쓰려면 none 이어야 합니다. gpt-4.x 는 '(보내지 않음)'을 고르세요.",
        )
        visibility = col3.selectbox(
            "공개 범위",
            list(VISIBILITY_LABELS),
            index=list(VISIBILITY_LABELS).index(agent.get("visibility", "private")),
            format_func=VISIBILITY_LABELS.get,
            help="개인: 나와 관리자만 / 부서: 같은 부서 사용자 / 전체: 모든 사용자",
        )
        use_temp = col4.checkbox("temperature 지정", value=agent.get("temperature") is not None)
        temperature = col4.slider("temperature", 0.0, 2.0, float(agent.get("temperature") or 0.7), 0.1)
        selected_tools = st.multiselect(
            "사용할 도구",
            tool_options,
            default=[t for t in agent.get("tools", []) if t in tool_options],
            format_func=lambda n: f"{n} ({scope_label(info[n]['allowed_roles'], info[n]['allowed_departments'])})",
            help="본인이 사용할 수 있는 도구만 붙일 수 있습니다. 도구는 대화하는 사람의 권한으로 실행됩니다.",
        )
        col_options = sorted(set(collections) | set(agent.get("doc_collections", [])))
        doc_collections = st.multiselect(
            "문서 검색 범위 (데이터 플랫폼 컬렉션)", col_options, default=agent.get("doc_collections", []),
            format_func=lambda c: f"{collections[c]['name']} ({c})" if c in collections else c,
            help="문서 검색 도구(dp_docs__search_documents)가 이 컬렉션에서만 찾도록 고정합니다. 비우면 전체. "
                 "어떤 문서를 볼 수 있는지는 대화하는 사람 기준으로 데이터 플랫폼이 판단합니다.",
        )
        share_options = sorted(set(people) | set(agent.get("shared_users", [])))
        shared_users = st.multiselect(
            "개인 공유 (공개 범위와 별개로 볼 수 있는 사람)", share_options, default=agent.get("shared_users", []),
            format_func=lambda u: f"{people[u]['display_name']} ({u} · {people[u]['department'] or '-'})" if u in people else u,
        )
        submitted = st.form_submit_button("저장", type="primary")

    if not submitted:
        return None
    if not name.strip():
        st.warning("이름을 입력하세요.")
        return None
    return {
        "name": name.strip(),
        "description": description,
        "system_prompt": system_prompt,
        "model": model.strip(),
        "temperature": temperature if use_temp else None,
        "reasoning_effort": reasoning_effort or None,
        "visibility": visibility,
        "tools": selected_tools,
        "shared_users": shared_users,
        "doc_collections": doc_collections,
    }


def tool_table(tools: list[dict]):
    st.dataframe(
        [{"도구": t["name"], "출처": "내장" if t["source"] == "builtin" else f"🔌 {t['source']}",
          "사용 권한": scope_label(t["allowed_roles"], t["allowed_departments"]),
          "상태": "사용" if t["enabled"] else "⛔ 중지", "위험": RISK_LABELS[t["risk"]],
          "내가 사용": "✅" if t["can_use"] else f"— ({t['denial_reason']})", "설명": t["description"]} for t in tools],
        hide_index=True, width="stretch",
    )


def page_agents(defaults: dict, me: dict):
    st.header("에이전트")
    col1, col2 = st.columns([3, 1])
    q = col1.text_input("검색", placeholder="이름·설명으로 검색", label_visibility="collapsed")
    mine = col2.checkbox("내 에이전트만")
    try:
        tools = api.list_tools()
        agents = api.list_agents(q=q, mine=mine)
    except api.ApiError as e:
        return show_error(e)

    try:
        people = {p["username"]: p for p in api.directory() if p["username"] != me["username"]}
    except api.ApiError:
        people = {}
    try:
        collections = {c["id"]: c for c in api.doc_collections()}
    except api.ApiError:
        collections = {}  # 데이터 플랫폼(문서 커넥터)에 연결할 수 없으면 기존 값만 보여준다

    if me["role"] in ("admin", "builder"):
        with st.expander("➕ 새 에이전트 만들기", expanded=False):
            data = agent_form("create_agent", tools, defaults, people, collections)
            if data:
                try:
                    api.create_agent(data)
                    st.success(f"'{data['name']}' 에이전트를 만들었습니다.")
                    st.rerun()
                except api.ApiError as e:
                    show_error(e)
    else:
        st.info("에이전트를 만들려면 제작자(builder) 이상 권한이 필요합니다. 관리자에게 요청하세요.")

    st.subheader(f"사용 가능한 에이전트 ({len(agents)})")
    for agent in agents:
        label = (f"**{agent['name']}** · {VISIBILITY_LABELS.get(agent['visibility'])} · 소유자 {agent['owner'] or '-'}"
                 f" — {agent['description'] or '설명 없음'}")
        with st.expander(label):
            st.caption(
                f"모델: {agent['model']} · reasoning_effort: {agent['reasoning_effort'] or '보내지 않음'}"
                f" · 도구: {', '.join(agent['tools']) or '없음'}"
                + (f" · 개인 공유: {', '.join(agent['shared_users'])}" if agent["shared_users"] else "")
                + (f" · 문서 범위: {', '.join(agent['doc_collections'])}" if agent["doc_collections"] else "")
            )
            if not agent["can_edit"]:
                st.text_area("시스템 프롬프트", agent["system_prompt"], disabled=True, key=f"sp_{agent['id']}")
                continue
            data = agent_form(f"edit_{agent['id']}", tools, defaults, people, collections, agent)
            if data:
                try:
                    api.update_agent(agent["id"], data)
                    st.success("저장했습니다.")
                    st.rerun()
                except api.ApiError as e:
                    show_error(e)
            if st.button("삭제", key=f"del_{agent['id']}"):
                try:
                    api.delete_agent(agent["id"])
                    st.rerun()
                except api.ApiError as e:
                    show_error(e)

    with st.expander("도구 목록과 사용 권한"):
        tool_table(tools)


# ---------- 채팅 ----------

def page_chat():
    try:
        agents = api.list_agents()
        tools = {t["name"]: t for t in api.list_tools()}
    except api.ApiError as e:
        return show_error(e)
    if not agents:
        st.info("사용할 수 있는 에이전트가 없습니다. '에이전트' 메뉴에서 만들거나 관리자에게 공유를 요청하세요.")
        return

    with st.sidebar:
        st.divider()
        by_id = {a["id"]: a for a in agents}
        agent_id = st.selectbox("에이전트", list(by_id), format_func=lambda i: by_id[i]["name"])
        agent = by_id[agent_id]

        try:
            convs = api.list_conversations(agent_id)
        except api.ApiError as e:
            return show_error(e)

        if st.button("➕ 새 대화", width="stretch"):
            conv = api.create_conversation(agent_id)
            st.session_state["conv_id"] = conv["id"]
            st.rerun()

        conv_ids = [c["id"] for c in convs]
        if st.session_state.get("conv_id") not in conv_ids:
            st.session_state["conv_id"] = conv_ids[0] if conv_ids else None

        titles = {c["id"]: c["title"] for c in convs}
        if conv_ids:
            st.radio("대화 목록", conv_ids, key="conv_id", format_func=lambda i: titles[i])
            if st.button("현재 대화 삭제", width="stretch"):
                api.delete_conversation(st.session_state["conv_id"])
                st.session_state.pop("conv_id")
                st.rerun()
        stream = st.toggle("답변 바로바로 보기 (스트리밍)", value=True, key="chat_stream",
                           help="끄면 답변이 끝난 뒤 한 번에 표시합니다")

    st.header(agent["name"])
    st.caption(f"{agent['description']}  ·  모델 {agent['model']}  ·  도구 {', '.join(agent['tools']) or '없음'}")
    blocked = [n for n in agent["tools"] if n in tools and not tools[n]["can_use"]]
    if blocked:
        st.warning("🔒 내 권한으로 쓸 수 없어 제외되는 도구: "
                   + ", ".join(f"**{n}** ({tools[n]['denial_reason']})" for n in blocked))
    st.caption("AI 답변은 초안입니다. 중요한 내용은 원문이나 담당자 확인 후 사용하세요. "
               "📄 \"…을 워드 파일로 만들어줘\", 📊 \"…을 엑셀로 정리해줘\"처럼 요청하면 내려받을 수 있는 파일을 만들어 드립니다.")

    if notice := st.session_state.pop("notice", None):
        st.warning(notice)

    conv_id = st.session_state.get("conv_id")
    pending = []
    if conv_id is not None:
        try:
            render_messages(api.list_messages(conv_id))
            pending = api.pending_approvals(conv_id)
        except api.ApiError as e:
            show_error(e)

    def after(result: dict | None):
        if not result:
            return
        usage = result.get("usage") or {}
        if usage:
            st.toast(f"토큰 사용량: 입력 {usage['prompt_tokens']} / 출력 {usage['completion_tokens']}")
        if result.get("pii_masked"):
            found = ", ".join(f"{k} {v}건" for k, v in result["pii_masked"].items())
            st.session_state["notice"] = f"개인정보가 감지되어 마스킹한 뒤 전송했습니다: {found}"
        st.rerun()

    if pending:
        # 실행 전 사람 승인: 데이터를 바꾸는 도구는 내용을 확인하고 승인해야 실행된다
        st.warning("✋ 실행 전 승인이 필요한 도구 호출이 있습니다. 내용을 확인하고 승인하거나 거부하세요. "
                   "결정하기 전에는 새 메시지를 보낼 수 없습니다.")
        for a in pending:
            with st.container(border=True):
                st.markdown(f"**🔧 {a['tool']}**  ·  {tools.get(a['tool'], {}).get('description', '')}")
                st.json(a["arguments"])
                c1, c2 = st.columns(2)
                approve = c1.button("✅ 승인하고 실행", key=f"approve_{a['id']}", type="primary", width="stretch")
                reject = c2.button("❌ 거부", key=f"reject_{a['id']}", width="stretch")
                if approve or reject:
                    try:
                        with st.chat_message("assistant"):
                            after(show_stream(api.decide_approval_stream(conv_id, a["id"], approve)))
                    except api.ApiError as e:
                        show_error(e)

    prompt = st.chat_input("메시지를 입력하세요 (주민등록번호·카드번호·휴대폰번호는 자동 마스킹됩니다)",
                           disabled=bool(pending))
    if prompt:
        try:
            if conv_id is None:
                conv_id = api.create_conversation(agent_id)["id"]
                st.session_state["conv_id"] = conv_id
            with st.chat_message("user"):
                st.markdown(prompt)
            with st.chat_message("assistant"):
                if stream:
                    result = show_stream(api.chat_stream(conv_id, prompt))
                else:
                    with st.spinner("에이전트가 작업 중입니다..."):
                        result = api.chat(conv_id, prompt)
            after(result)
        except api.ApiError as e:
            show_error(e)


# ---------- 관리자 ----------

def admin_users():
    with st.expander("➕ 사용자 추가"):
        with st.form("create_user"):
            c1, c2 = st.columns(2)
            username = c1.text_input("아이디 (영문·숫자·._-)")
            display_name = c2.text_input("이름")
            department = c1.text_input("부서")
            role = c2.selectbox("역할", list(ROLE_LABELS), index=2, format_func=ROLE_LABELS.get)
            if st.form_submit_button("추가", type="primary"):
                try:
                    api.create_user({"username": username, "display_name": display_name,
                                     "department": department, "role": role})
                    st.success(f"{username} 을(를) 추가했습니다.")
                except api.ApiError as e:
                    show_error(e)
    try:
        users = api.list_users()
    except api.ApiError as e:
        return show_error(e)
    st.dataframe(
        [{"ID": u["id"], "아이디": u["username"], "이름": u["display_name"], "부서": u["department"],
          "역할": ROLE_LABELS[u["role"]],
          "일일 토큰 한도": "기본값" if u["daily_token_limit"] is None else (f"{u['daily_token_limit']:,}" if u["daily_token_limit"] else "무제한"),
          "상태": "활성" if u["is_active"] else "비활성"} for u in users],
        hide_index=True, width="stretch",
    )
    by_id = {u["id"]: u for u in users}
    uid = st.selectbox("수정할 사용자", list(by_id), format_func=lambda i: f"{by_id[i]['username']} ({by_id[i]['display_name']})")
    u = by_id[uid]
    with st.form(f"edit_user_{uid}"):
        c1, c2 = st.columns(2)
        department = c1.text_input("부서", u["department"])
        display_name = c2.text_input("이름", u["display_name"])
        role = c1.selectbox("역할", list(ROLE_LABELS), index=list(ROLE_LABELS).index(u["role"]), format_func=ROLE_LABELS.get)
        is_active = st.checkbox("활성", value=u["is_active"], help="퇴사·휴직 시 비활성화하면 즉시 사용이 막힙니다")
        st.caption("개별 도구 권한과 토큰 한도는 '개인별 권한' 탭에서 설정합니다. "
                   "데이터·문서 열람 권한은 데이터 플랫폼에서 관리합니다.")
        if st.form_submit_button("저장"):
            try:
                api.update_user(uid, {"department": department, "display_name": display_name, "role": role,
                                      "is_active": is_active})
                st.rerun()
            except api.ApiError as e:
                show_error(e)
    if st.button("🔑 외부 연동용 API 키 발급·재발급 (기존 키 즉시 무효)", key=f"rotate_{uid}"):
        try:
            r = api.rotate_key(uid)
            st.success(f"{r['username']} 의 API 키입니다. **지금만 표시**되니 안전하게 전달하세요. (X-API-Key 헤더로 사용)")
            st.code(r["api_key"])
        except api.ApiError as e:
            show_error(e)


def admin_tool_policies():
    st.caption("도구는 **대화하는 사람의 권한**으로 실행됩니다. 권한이 없으면 그 도구를 빼고 답변합니다. "
               "역할·부서를 비우면 제한이 없습니다. '사용 중지'는 전사 차단(긴급 차단용)입니다. "
               "'실행 전 승인'이 켜진 도구는 사용자가 내용을 확인하고 승인해야 실행됩니다.")
    try:
        policies = api.tool_policies()
        departments = api.departments()
    except api.ApiError as e:
        return show_error(e)
    st.dataframe(
        [{"도구": p["name"], "출처": "내장" if p["source"] == "builtin" else f"🔌 {p['source']}",
          "사용 권한": scope_label(p["allowed_roles"], p["allowed_departments"]),
          "상태": "사용" if p["enabled"] else "⛔ 중지", "실행 전 승인": "✋ 필요" if p["requires_approval"] else "",
          "위험": RISK_LABELS[p["risk"]], "설명": p["description"]}
         for p in policies],
        hide_index=True, width="stretch",
    )
    by_name = {p["name"]: p for p in policies}
    name = st.selectbox("수정할 도구", list(by_name))
    p = by_name[name]
    with st.form(f"tool_policy_{name}"):
        enabled = st.checkbox("사용", value=p["enabled"], help="해제하면 모든 사용자가 이 도구를 쓸 수 없습니다")
        approval = st.checkbox("실행 전 사람 승인 필요", value=p["requires_approval"],
                               help="채팅에서는 사용자가 승인해야 실행됩니다. 스케줄·멀티 에이전트 위임·쓰기 차단 웹훅처럼 "
                                    "승인할 사람이 없는 실행에서는 이 도구를 빼고 실행합니다. 데이터를 바꾸는 도구는 기본으로 켜져 있습니다.")
        roles = st.multiselect("허용 역할 (비우면 모든 역할)", list(ROLE_LABELS), default=p["allowed_roles"] or [],
                               format_func=ROLE_LABELS.get)
        depts = st.multiselect("허용 부서 (비우면 모든 부서)", sorted(set(departments) | set(p["allowed_departments"] or [])),
                               default=p["allowed_departments"] or [], accept_new_options=True)
        if st.form_submit_button("저장", type="primary"):
            try:
                api.update_tool_policy(name, {"enabled": enabled, "allowed_roles": roles or None,
                                              "allowed_departments": depts or None, "requires_approval": approval})
                st.rerun()
            except api.ApiError as e:
                show_error(e)


def admin_token_limits():
    try:
        settings = api.get_settings()
        rows = api.usage(1)
    except api.ApiError as e:
        return show_error(e)
    with st.form("token_limit"):
        limit = st.number_input("전체 기본 일일 토큰 한도 (사용자 1명 기준, 0 = 무제한)", 0, 100_000_000,
                                settings["daily_token_limit"], step=10_000)
        st.caption("사용자별 개별 한도는 '개인별 권한' 탭에서 지정합니다. 한도를 넘으면 그날은 채팅·자동 라우팅이 막힙니다(429). "
                   "토큰에는 채팅과 자동 라우팅 판단이 모두 포함됩니다.")
        if st.form_submit_button("저장", type="primary"):
            try:
                api.update_settings({"daily_token_limit": int(limit)})
                st.rerun()
            except api.ApiError as e:
                show_error(e)
    st.subheader("오늘 사용 현황")
    st.dataframe(
        [{"사용자": r["username"], "부서": r["department"], "요청 수": r["requests"], "토큰": r["tokens"],
          "한도": f"{r['effective_token_limit']:,}" if r["effective_token_limit"] else "무제한",
          "사용률": f"{r['tokens'] / r['effective_token_limit']:.0%}" if r["effective_token_limit"] else "-"}
         for r in rows],
        hide_index=True, width="stretch",
    )


AUDIT_ACTIONS = ["", "chat", "orchestrate", "route", "schedule.run", "webhook.receive", "webhook.run",
                 "webhook.rejected", "connector.call", "tool.blocked", "tool.denied", "tool.approval", "feedback",
                 "agent.create", "agent.update", "agent.delete", "agent.tool_denied", "tool_policy.update",
                 "tool_override.update", "setting.update", "schedule.create", "schedule.update", "schedule.delete",
                 "webhook.create", "webhook.update", "webhook.delete", "webhook.rotate_token",
                 "connector.request", "connector.approve", "connector.reject", "connector.tool_review",
                 "connector.allowed_hosts", "connector.update", "connector.delete",
                 "user.create", "user.update", "user.rotate_key", "auth.failed", "authz.denied", "system.bootstrap"]


def admin_audit():
    c1, c2, c3 = st.columns(3)
    action = c1.selectbox("동작", AUDIT_ACTIONS, format_func=lambda v: v or "(전체)")
    outcome = c2.selectbox("결과", ["", "success", "denied", "error"], format_func=lambda v: v or "(전체)")
    limit = c3.number_input("건수", 10, 1000, 100, step=10)
    try:
        logs = api.audit_logs(action=action, outcome=outcome, limit=limit)
    except api.ApiError as e:
        return show_error(e)
    st.dataframe(
        [{"시각(UTC)": l["created_at"][:19].replace("T", " "), "사용자": l["username"], "동작": l["action"],
          "결과": l["outcome"], "대상": f"{l['target_type'] or ''}:{l['target_id'] or ''}".strip(":"),
          "토큰": l["tokens"], "IP": l["client_ip"],
          "상세": json.dumps(l["detail"], ensure_ascii=False) if l["detail"] else ""} for l in logs],
        hide_index=True, width="stretch",
    )


def page_admin():
    st.header("관리자")
    tab_users, tab_perms, tab_tools, tab_limits, tab_usage, tab_audit = st.tabs(
        ["사용자", "개인별 권한", "도구 권한", "토큰 한도", "사용량", "감사 로그"])
    with tab_users:
        admin_users()
    with tab_perms:
        permissions.admin_permissions()
    with tab_tools:
        admin_tool_policies()
    with tab_limits:
        admin_token_limits()
    with tab_usage:
        days = st.number_input("기간 (최근 N일, 1 = 오늘)", 1, 90, 7)
        try:
            rows = api.usage(days)
        except api.ApiError as e:
            return show_error(e)
        st.dataframe([{"사용자": r["username"], "부서": r["department"], "요청 수": r["requests"], "토큰": r["tokens"]}
                      for r in rows], hide_index=True, width="stretch")
    with tab_audit:
        admin_audit()


# ---------- 메인 ----------

with st.sidebar:
    st.title("🤖 Agent Platform")
    try:
        defaults = api.health()
    except api.ApiError as e:
        st.error(str(e))
        st.stop()
    me = login(defaults)

if me is None:
    st.info("왼쪽에서 권한을 선택하면 그 사용자로 들어갑니다." if defaults.get("auth_mode") == "mock"
            else "왼쪽에서 API 키로 로그인하세요.")
    st.stop()

with st.sidebar:
    st.markdown(f"**{me['display_name'] or me['username']}** · {ROLE_LABELS[me['role']]}")
    st.caption(me["department"] or "부서 없음")
    used, limit = me["tokens_today"], me["effective_token_limit"]
    if limit:
        st.progress(min(1.0, used / limit), text=f"오늘 토큰 {used:,} / {limit:,}"
                    + (" (개별 한도)" if me["token_limit_source"] == "user" else ""))
    else:
        st.caption(f"오늘 토큰 {used:,} (한도 없음)")
    if defaults.get("auth_mode") != "mock" and st.button("로그아웃", width="stretch"):
        reset_user_state()
        st.rerun()
    st.divider()
    menu = (["멀티 에이전트", "에이전트 채팅", "스케줄"] + (["웹훅"] if me["role"] in ("admin", "builder") else [])
            + ["에이전트", "문서"] + (["대시보드", "커넥터", "관리자"] if me["role"] == "admin" else [])
            + (["커넥터"] if me["role"] == "builder" else [])  # 제작자는 커넥터 등록 요청만
            + (["데이터 플랫폼 (MOCK)"] if defaults.get("auth_mode") == "mock" else []))  # 시험용, 운영 모드에선 숨김
    page = st.radio("메뉴", menu, label_visibility="collapsed")

if page == "멀티 에이전트":
    multi_agent.page_multi_agent()
elif page == "에이전트 채팅":
    page_chat()
elif page == "스케줄":
    schedules.page_schedules(me)
elif page == "웹훅":
    webhooks.page_webhooks(me)
elif page == "대시보드":
    dashboard.page_dashboard()
elif page == "커넥터":
    connectors.page_connectors(me)
elif page == "에이전트":
    page_agents(defaults, me)
elif page == "문서":
    documents.page_documents()
elif page == "데이터 플랫폼 (MOCK)":
    data_platform.page_data_platform(me)
else:
    page_admin()
