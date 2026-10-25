"""자동 라우팅 화면: 요청 → 알맞은 에이전트 선택 → 실행. 이어지는 질문은 같은 에이전트로 계속한다."""
import streamlit as st

import api
from ui_common import render_messages, show_error


def show_route_card(r: dict):
    if r["agent"]:
        msg = f"🧭 **{r['agent']['name']}** 에이전트를 선택했습니다 · 확신도 {r['confidence']:.0%}\n\n{r['reason']}"
        if r["conversation_id"] is None:
            msg += "\n\n_(미리보기: 실행하지 않았습니다)_"
        st.success(msg)
    else:
        st.warning(f"🧭 알맞은 에이전트를 찾지 못해 실행하지 않았습니다.\n\n{r['reason']}")
    blocked = (r.get("chat") or {}).get("blocked_tools") or []
    if blocked:
        st.warning("🔒 내 권한으로 제외된 도구: " + ", ".join(f"**{b['tool']}** ({b['reason']})" for b in blocked))
    with st.expander(f"검토한 후보 에이전트 {len(r['candidates'])}개 · 라우팅 판단 토큰 {r['route_tokens']:,}"):
        for c in r["candidates"]:
            note = f" — 🔒 내게 제외되는 도구: {', '.join(c['blocked_tools'])}" if c["blocked_tools"] else ""
            st.markdown(f"- {c['name']}{note}")


def page_routing():
    ss = st.session_state
    st.header("🧭 자동 라우팅")
    st.caption("요청을 입력하면 **내가 쓸 수 있는 에이전트와 도구** 중에서 가장 알맞은 에이전트를 골라 실행합니다. "
               "권한 밖 데이터가 필요한 요청은 실행하지 않습니다. 이어지는 질문은 같은 에이전트로 계속합니다.")
    try:
        agents = {a["id"]: a for a in api.list_agents()}
        convs = api.list_conversations(source="route", limit=20)
    except api.ApiError as e:
        return show_error(e)

    with st.sidebar:
        st.divider()
        if st.button("➕ 새 요청 (다시 라우팅)", width="stretch"):
            ss.pop("route_conv", None)
            ss.pop("route_info", None)
            st.rerun()
        titles = {c["id"]: c["title"] for c in convs}
        options = [None, *titles]
        current = ss.get("route_conv")
        picked = st.selectbox("최근 라우팅 대화", options, index=options.index(current) if current in options else 0,
                              format_func=lambda i: "(새 요청)" if i is None else titles[i])
        if picked != current:
            ss["route_conv"] = picked
            ss.pop("route_info", None)
            st.rerun()

    dry_run = st.toggle("미리보기만 (에이전트를 고르기만 하고 실행하지 않음)", key="route_dry")
    st.caption("AI 답변은 초안입니다. 중요한 내용은 원문이나 담당자 확인 후 사용하세요.")
    if info := ss.get("route_info"):
        show_route_card(info)

    conv_id = ss.get("route_conv")
    if conv_id:
        conv = next((c for c in convs if c["id"] == conv_id), None)
        if conv and not info:
            agent = agents.get(conv["agent_id"])
            st.info(f"🧭 이 대화의 에이전트: **{agent['name'] if agent else '(볼 수 없는 에이전트)'}**")
        try:
            render_messages(api.list_messages(conv_id))
        except api.ApiError as e:
            show_error(e)

    prompt = st.chat_input("무엇을 도와드릴까요? 예) 오늘 관제 알람 현황 요약 · 보안사고 신고 기한 · 이번 분기 영업 현황")
    if prompt:
        with st.chat_message("user"):
            st.markdown(prompt)
        try:
            if conv_id:
                with st.spinner("에이전트가 작업 중입니다..."):
                    api.chat(conv_id, prompt)
            else:
                with st.spinner("알맞은 에이전트를 찾아 실행하는 중입니다..."):
                    r = api.route(prompt, dry_run=dry_run)
                ss["route_info"] = r
                if r["conversation_id"]:
                    ss["route_conv"] = r["conversation_id"]
            st.rerun()
        except api.ApiError as e:
            show_error(e)
