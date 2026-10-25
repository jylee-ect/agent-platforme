"""관리자 대시보드.

차트는 모두 단일 계열·단일 축이다 (범례·이중 축 없이 제목이 무엇을 보여주는지 말한다). 각 차트의 수치는 표로도 볼 수 있다.
"""
import pandas as pd
import streamlit as st

import api
from ui_common import show_error

ACTION_LABELS = {"chat": "채팅(한도·권한)", "tool.blocked": "도구 제외", "tool.denied": "도구 호출 거부",
                 "knowledge.read": "문서 열람", "agent.create": "에이전트 생성", "agent.update": "에이전트 수정",
                 "agent.delete": "에이전트 삭제", "agent.tool_denied": "도구 부착", "auth.failed": "식별 실패",
                 "authz.denied": "관리 기능 접근", "route": "자동 라우팅"}


def hbar(rows: list[dict], label: str, value: str, title: str, value_label: str):
    st.markdown(f"**{title}**")
    if not rows:
        st.caption("데이터 없음")
        return
    df = pd.DataFrame(rows)[[label, value]].rename(columns={label: "항목", value: value_label})
    st.bar_chart(df, x="항목", y=value_label, horizontal=True, height=max(160, 36 * len(df)))


def page_dashboard():
    st.header("📊 관리자 대시보드")
    days = st.radio("기간", [7, 14, 30], index=1, horizontal=True, format_func=lambda d: f"최근 {d}일")
    try:
        d = api.dashboard(days)
    except api.ApiError as e:
        return show_error(e)
    k = d["kpis"]

    st.subheader("오늘")
    c = st.columns(4)
    c[0].metric("오늘 사용한 사람", f"{k['active_users_today']} / {k['active_users']}", help="오늘 토큰을 쓴 사람 / 활성 계정")
    c[1].metric("채팅 실행", f"{k['chats_today']:,}")
    c[2].metric("토큰", f"{k['tokens_today']:,}", help="채팅 + 자동 라우팅 판단")
    c[3].metric("자동 라우팅", f"{k['routes_today']:,}", help=f"그중 알맞은 에이전트 없음 {k['routes_no_agent_today']}건")
    c = st.columns(4)
    c[0].metric("권한 거부", f"{k['denied_today']:,}", help="감사 로그 outcome=denied")
    c[1].metric("오류", f"{k['errors_today']:,}")
    c[2].metric("스케줄 실행", f"{k['schedule_runs_today']:,}",
                help=f"활성 스케줄 {k['schedules_enabled']}개 · 실패·건너뜀 {k['schedule_failed_today']}건")
    c[3].metric("토큰 한도 80% 이상", f"{k['users_near_limit']}명")
    st.caption(f"에이전트 {k['agents']}개 (전체 공개 {k['public_agents']}개) · 사용자 {k['users']}명")

    daily = pd.DataFrame(d["daily"]).rename(columns={"date": "날짜", "tokens": "토큰", "chats": "채팅", "routes": "라우팅",
                                                     "denied": "권한 거부", "errors": "오류"}).set_index("날짜")
    st.subheader(f"추이 (최근 {days}일)")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**일별 토큰 사용량**")
        st.line_chart(daily["토큰"], height=240)
    with c2:
        st.markdown("**일별 채팅 실행 수**")
        st.bar_chart(daily["채팅"], height=240)
    with st.expander("일별 수치 표로 보기"):
        st.dataframe(daily, width="stretch")

    st.subheader("분포")
    c1, c2 = st.columns(2)
    with c1:
        hbar(d["by_department"], "department", "tokens", "부서별 토큰", "토큰")
        hbar([{**r, "action": ACTION_LABELS.get(r["action"], r["action"])} for r in d["denied_by_action"]],
             "action", "count", "권한 거부 유형", "건수")
    with c2:
        hbar(d["top_agents"], "name", "chats", "에이전트별 채팅 수 (상위 10)", "채팅")
        hbar(d["routing"], "agent", "count", "자동 라우팅 결과", "건수")

    st.subheader("사용자")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**토큰 사용 상위 10명 (기간 합계)**")
        st.dataframe([{"사용자": r["username"], "부서": r["department"], "토큰": r["tokens"], "채팅": r["chats"],
                       "오늘 토큰": r["tokens_today"]} for r in d["top_users"]], hide_index=True, width="stretch")
    with c2:
        st.markdown("**⚠️ 오늘 토큰 한도 80% 이상**")
        if d["near_limit"]:
            st.dataframe([{"사용자": r["username"], "부서": r["department"], "오늘 토큰": r["tokens_today"],
                           "한도": r["limit"], "사용률": f"{r['tokens_today'] / r['limit']:.0%}"} for r in d["near_limit"]],
                         hide_index=True, width="stretch")
        else:
            st.caption("없음")

    st.markdown("**최근 오류 (최대 10건)**")
    if d["recent_errors"]:
        st.dataframe([{"시각": e["time"], "사용자": e["username"], "동작": e["action"], "내용": e["error"]}
                      for e in d["recent_errors"]], hide_index=True, width="stretch")
    else:
        st.caption("없음")
