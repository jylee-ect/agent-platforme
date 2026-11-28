"""멀티 에이전트 화면: 요청 → 오케스트레이터가 여러 에이전트에게 나눠 맡김 → 종합 답변. 이어서 물으면 같은 작업에서 계속한다."""
import streamlit as st

import api
from ui_common import file_buttons, run_footer, show_error, show_stream

STEP_ICONS = {"success": "✅", "error": "❌", "denied": "🚫", "limit": "⏹"}
SOURCE_ICONS = {"schedule": "⏰ ", "webhook": "🪝 "}


def show_steps(steps: list[dict]):
    if not steps:
        st.caption("🤝 에이전트를 호출하지 않고 오케스트레이터가 직접 답했습니다.")
        return
    names = list(dict.fromkeys(s["agent_name"] or "?" for s in steps))
    tokens = sum(s["tokens"] for s in steps)
    with st.expander(f"🤝 협업 과정 — 에이전트 {len(names)}개 · 위임 {len(steps)}회 · 토큰 {tokens:,}"):
        for i, s in enumerate(steps, 1):
            with st.container(border=True):
                st.markdown(f"**{i}. {STEP_ICONS.get(s['status'], '')} {s['agent_name'] or '(사용할 수 없는 에이전트)'}**"
                            f" · {s['elapsed_ms'] / 1000:.1f}초 · 토큰 {s['tokens']:,}")
                st.caption(f"맡긴 작업: {s['task']}")
                if s["tools_called"]:
                    st.caption("사용한 도구: " + ", ".join(s["tools_called"]))
                if s["blocked_tools"]:
                    st.caption("🔒 내 권한으로 제외된 도구: " + ", ".join(s["blocked_tools"]))
                if s["error"]:
                    st.error(s["error"])
                elif s["reply"]:
                    st.markdown(s["reply"])


def page_multi_agent():
    ss = st.session_state
    st.header("🤝 멀티 에이전트")
    st.caption("요청을 입력하면 오케스트레이터가 일을 나눠 **내가 쓸 수 있는 에이전트 여러 개**에게 맡기고, 결과를 모아 답합니다. "
               "데이터 접근 권한은 데이터 플랫폼이 판단하며, 거부된 내용은 사유와 함께 알려 드립니다. "
               "이어서 물으면 같은 작업에서 맥락을 유지합니다.")
    try:
        works = api.list_orchestrations()
    except api.ApiError as e:
        return show_error(e)

    with st.sidebar:
        st.divider()
        if st.button("➕ 새 요청", width="stretch"):
            ss.pop("orch_id", None)
            st.rerun()
        titles = {w["id"]: SOURCE_ICONS.get(w["source"], "") + w["title"] for w in works}
        options = [None, *titles]
        current = ss.get("orch_id")
        picked = st.selectbox("최근 작업", options, index=options.index(current) if current in options else 0,
                              format_func=lambda i: "(새 요청)" if i is None else titles[i])
        if picked != current:
            ss["orch_id"] = picked
            st.rerun()
        if current and st.button("현재 작업 삭제", width="stretch"):
            try:
                api.delete_orchestration(current)
                ss.pop("orch_id", None)
                st.rerun()
            except api.ApiError as e:
                show_error(e)
        stream = st.toggle("진행 상황·답변 바로바로 보기 (스트리밍)", value=True, key="orch_stream",
                           help="어느 에이전트에게 무엇을 맡겼는지와 답변을 실시간으로 보여줍니다")

    st.caption("AI 답변은 초안입니다. 중요한 내용은 원문이나 담당자 확인 후 사용하세요. "
               "📄 \"…을 워드 파일로 만들어줘\", 📊 \"…을 엑셀로 정리해줘\"처럼 요청하면 내려받을 수 있는 파일을 만들어 드립니다.")
    if notice := ss.pop("orch_notice", None):
        st.warning(notice)

    orch_id = ss.get("orch_id")
    if orch_id:
        try:
            detail = api.get_orchestration(orch_id)
        except api.ApiError as e:
            detail = None
            show_error(e)
        for t in (detail or {}).get("turns", []):
            with st.chat_message("user"):
                st.markdown(t["request"])
            with st.chat_message("assistant"):
                show_steps(t["steps"])
                st.markdown(t["answer"] or "_(답변 없음 — 실행 중 오류가 났습니다)_")
                file_buttons(t.get("files") or [], f"o{orch_id}_{t['turn']}")
                if t.get("run_id"):
                    run_footer(t["run_id"], f"o{orch_id}_{t['turn']}")

    prompt = st.chat_input("무엇을 도와드릴까요? 예) 부서A 3분기 영업 실적을 정리하고 관련 전략 문서 요점도 같이 알려줘")
    if prompt:
        with st.chat_message("user"):
            st.markdown(prompt)
        try:
            with st.chat_message("assistant"):
                if stream:
                    r = show_stream(api.orchestrate_stream(prompt, orch_id))
                else:
                    with st.spinner("오케스트레이터가 에이전트들에게 일을 나눠 맡기는 중입니다..."):
                        r = api.orchestrate(prompt, orch_id)
            if not r:
                return
            ss["orch_id"] = r["orchestration_id"]
            if r.get("pii_masked"):
                found = ", ".join(f"{k} {v}건" for k, v in r["pii_masked"].items())
                ss["orch_notice"] = f"개인정보가 감지되어 마스킹한 뒤 전송했습니다: {found}"
            u = r["usage"]
            st.toast(f"토큰 {u['total_tokens']:,} (오케스트레이터 {u['orchestrator_tokens']:,} · 에이전트 {u['agent_tokens']:,})")
            st.rerun()
        except api.ApiError as e:
            show_error(e)
