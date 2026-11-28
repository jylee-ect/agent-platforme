"""스케줄 화면: 정해진 시각에 요청을 실행 (에이전트 지정 또는 멀티 에이전트)."""
from datetime import datetime, time, timedelta

import streamlit as st

import api
from ui_common import show_error

KIND_LABELS = {"daily": "매일", "interval": "주기", "once": "한 번"}
STATUS_LABELS = {"success": "✅ 성공", "no_agent": "⚠️ 에이전트를 쓰지 못함", "failed": "❌ 실패",
                 "skipped": "⏭ 건너뜀", "running": "⏳ 실행 중", None: "—"}


def schedule_form(agents: dict) -> dict | None:
    with st.form("create_schedule", clear_on_submit=True):
        name = st.text_input("이름", placeholder="예) 아침 관제 요약")
        prompt = st.text_area("요청 내용", placeholder="예) 오늘 관제 알람 현황을 요약하고, 침입·화재 알람이 있으면 강조해줘")
        agent_id = st.selectbox("에이전트", [None, *agents], format_func=lambda i: "🤝 멀티 에이전트 (실행할 때마다 알맞은 에이전트들을 조합)"
                                if i is None else agents[i]["name"])
        kind = st.radio("실행 주기", list(KIND_LABELS), format_func=KIND_LABELS.get, horizontal=True)
        c1, c2 = st.columns(2)
        daily_time = c1.time_input("매일: 실행 시각", value=time(9, 0))
        interval = c2.number_input("주기: 몇 분마다", 1, 10080, 60)
        soon = datetime.now() + timedelta(minutes=5)
        run_date = c1.date_input("한 번: 날짜", value=soon.date())
        run_time = c2.time_input("한 번: 시각", value=soon.time().replace(second=0, microsecond=0))
        enabled = st.checkbox("사용", value=True)
        if not st.form_submit_button("추가", type="primary"):
            return None
    if not name.strip() or not prompt.strip():
        st.warning("이름과 요청 내용을 입력하세요.")
        return None
    data = {"name": name.strip(), "prompt": prompt.strip(), "agent_id": agent_id, "schedule_type": kind, "enabled": enabled}
    if kind == "daily":
        data["daily_time"] = daily_time.strftime("%H:%M")
    elif kind == "interval":
        data["interval_minutes"] = int(interval)
    else:
        data["run_at"] = datetime.combine(run_date, run_time).astimezone().isoformat()
    return data


def page_schedules(me: dict):
    st.header("⏰ 스케줄")
    st.caption("정해진 시각에 요청을 자동으로 실행합니다. 에이전트를 **멀티 에이전트**로 두면 실행할 때마다 알맞은 에이전트 여러 개를 조합해 처리합니다. "
               "실행은 **내 권한과 토큰 한도**로 하고, 결과는 실행 이력과 채팅 대화 목록에 남습니다.")
    try:
        agents = {a["id"]: a for a in api.list_agents()}
    except api.ApiError as e:
        return show_error(e)

    with st.expander("➕ 새 스케줄"):
        data = schedule_form(agents)
        if data:
            try:
                api.create_schedule(data)
                st.success(f"'{data['name']}' 스케줄을 추가했습니다.")
            except api.ApiError as e:
                show_error(e)

    show_all = me["role"] == "admin" and st.toggle("전체 사용자 스케줄 보기 (관리자)")
    try:
        schedules = api.list_schedules(all_users=show_all)
    except api.ApiError as e:
        return show_error(e)
    if not schedules:
        st.info("등록된 스케줄이 없습니다.")
        return

    st.dataframe(
        [{"ID": s["id"], "이름": s["name"], "소유자": s["owner"], "에이전트": s["agent_name"] or "🤝 멀티 에이전트",
          "주기": s["rule"], "다음 실행": s["next_run_local"] or "—", "마지막 실행": s["last_run_local"] or "—",
          "마지막 결과": STATUS_LABELS.get(s["last_status"], s["last_status"]), "상태": "사용" if s["enabled"] else "⏸ 중지"}
         for s in schedules],
        hide_index=True, width="stretch",
    )

    by_id = {s["id"]: s for s in schedules}
    sid = st.selectbox("스케줄 선택", list(by_id), format_func=lambda i: f"#{i} {by_id[i]['name']} ({by_id[i]['owner']})")
    s = by_id[sid]
    if s["is_mine"]:
        st.markdown(f"**요청 내용**: {s['prompt']}")
    else:
        st.caption("다른 사람의 스케줄입니다. 관리자는 사용/중지·삭제만 할 수 있고, 요청 내용과 실행 결과는 소유자만 봅니다.")

    c1, c2, c3 = st.columns(3)
    if s["is_mine"] and c1.button("▶ 지금 실행", width="stretch"):
        with st.spinner("실행 중입니다..."):
            try:
                r = api.run_schedule(sid)
                st.toast(f"실행 결과: {STATUS_LABELS.get(r['status'], r['status'])}")
            except api.ApiError as e:
                show_error(e)
    if c2.button("⏸ 중지" if s["enabled"] else "▶ 사용", width="stretch"):
        try:
            api.update_schedule(sid, {"enabled": not s["enabled"]})
            st.rerun()
        except api.ApiError as e:
            show_error(e)
    if c3.button("🗑 삭제", width="stretch"):
        try:
            api.delete_schedule(sid)
            st.rerun()
        except api.ApiError as e:
            show_error(e)

    st.subheader("실행 이력")
    try:
        runs = api.schedule_runs(sid)
    except api.ApiError as e:
        return show_error(e)
    if not runs:
        st.caption("아직 실행 기록이 없습니다.")
        return
    st.dataframe(
        [{"시각": r["started_local"], "트리거": "자동" if r["trigger"] == "scheduler" else "수동",
          "결과": STATUS_LABELS.get(r["status"], r["status"]), "에이전트": r["agent_name"] or "—", "토큰": r["tokens"],
          "오류": r["error"] or ""} for r in runs],
        hide_index=True, width="stretch",
    )
    latest = runs[0]
    if s["is_mine"] and (latest["reply_preview"] or latest["route_reason"]):
        with st.expander(f"최근 실행 결과 ({latest['started_local']})", expanded=True):
            if latest["route_reason"]:
                st.caption(f"🧭 선택 이유: {latest['route_reason']}")
            if latest["reply_preview"]:
                st.markdown(latest["reply_preview"])
                st.caption(f"협업 과정은 '멀티 에이전트' 메뉴의 작업 #{latest['orchestration_id']} 에서 볼 수 있습니다."
                           if latest["orchestration_id"] else
                           "전체 대화는 '에이전트 채팅' 메뉴의 해당 에이전트 대화 목록에 '[스케줄] 이름'으로 남아 있습니다.")
