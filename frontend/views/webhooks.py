"""웹훅 화면: 외부 시스템 이벤트가 오면 에이전트(기본: 멀티 에이전트)를 실행하는 입구를 만든다 (제작자·관리자)."""
import json

import streamlit as st

import api
from ui_common import show_error

STATUS_LABELS = {"accepted": "📥 접수", "running": "⏳ 실행 중", "success": "✅ 성공", "no_agent": "⚠️ 알맞은 에이전트 없음",
                 "failed": "❌ 실패", "skipped": "⏭ 건너뜀"}
SAMPLE = {"source": "access-control", "event": "door_forced_open", "site_id": "S-GN01", "door": "D3",
          "severity": "high", "message": "강남 사옥 D3 출입문 강제 개방 감지"}


def show_token(hook: dict):
    """토큰은 이때 한 번만 보인다."""
    url = f"{api.BACKEND_URL}{hook['path']}"
    st.success(f"'{hook['name']}' 웹훅 토큰입니다. **지금만 표시되니** 외부 시스템 설정에 저장하세요.")
    st.code(hook["token"], language=None)
    st.markdown("외부 시스템에서 보내는 방법 (PowerShell 예시)")
    st.code(f"Invoke-RestMethod -Method Post -Uri \"{url}?wait=true\" -ContentType \"application/json\" "
            f"-Headers @{{\"X-Webhook-Token\"=\"{hook['token']}\"}} -Body '{json.dumps(SAMPLE, ensure_ascii=False)}'",
            language="powershell")
    st.code(f".\\.venv\\Scripts\\python.exe mock_systems\\send_event.py --hook {hook['id']} --token {hook['token']} "
            f"--scenario door_alarm --wait", language="powershell")


def webhook_form(agents: dict) -> dict | None:
    with st.form("create_webhook", clear_on_submit=True):
        name = st.text_input("이름", placeholder="예) 출입 알람 대응")
        description = st.text_input("설명", placeholder="어느 시스템의 어떤 이벤트를 받는지")
        agent_id = st.selectbox("실행할 에이전트", [None, *agents], format_func=lambda i: "🤝 멀티 에이전트 (알맞은 에이전트들을 조합)"
                                if i is None else agents[i]["name"])
        template = st.text_area("요청 내용", height=110,
                                value="외부 시스템에서 아래 이벤트가 도착했습니다. 이벤트 내용을 확인하고, 관련 정보를 조회해 "
                                      "상황 요약과 필요한 조치를 정리하세요.\n\n{payload}",
                                help="{payload} 자리에 이벤트 데이터가 들어갑니다 (없으면 끝에 붙음)")
        per_minute = st.number_input("분당 최대 수신 건수", 1, 600, 10, help="넘으면 429 로 거부합니다 (폭주·비용 방지)")
        block_write = st.checkbox("데이터를 바꾸는 도구 차단 (권장)", value=True,
                                  help="웹훅에는 승인할 사람이 없습니다. 켜 두면 '실행 전 승인'이 필요한 도구를 빼고 실행합니다. "
                                       "끄면 그런 도구도 승인 없이 실행되니, 정해진 처리(예: 티켓 생성)만 하는 웹훅에서만 끄세요.")
        if not st.form_submit_button("만들기", type="primary"):
            return None
    if not name.strip() or not template.strip():
        st.warning("이름과 요청 내용을 입력하세요.")
        return None
    return {"name": name.strip(), "description": description, "agent_id": agent_id, "prompt_template": template,
            "max_per_minute": int(per_minute), "block_write_tools": block_write}


def page_webhooks(me: dict):
    st.header("🪝 웹훅")
    st.caption("외부 시스템(관제·ITSM·CRM 등)이 이벤트를 보내면 **내 권한과 토큰 한도**로 에이전트를 실행합니다. "
               "에이전트를 지정하지 않으면 멀티 에이전트가 이벤트에 맞는 에이전트들을 골라 처리합니다. "
               "결과는 수신 이력과 '멀티 에이전트' 메뉴의 작업 목록(🪝)에 남습니다.")
    try:
        agents = {a["id"]: a for a in api.list_agents()}
    except api.ApiError as e:
        return show_error(e)

    if created := st.session_state.pop("new_webhook", None):
        show_token(created)
    with st.expander("➕ 새 웹훅"):
        data = webhook_form(agents)
        if data:
            try:
                st.session_state["new_webhook"] = api.create_webhook(data)
                st.rerun()
            except api.ApiError as e:
                show_error(e)

    show_all = me["role"] == "admin" and st.toggle("전체 사용자 웹훅 보기 (관리자)")
    try:
        hooks = api.list_webhooks(all_users=show_all)
    except api.ApiError as e:
        return show_error(e)
    if not hooks:
        st.info("등록된 웹훅이 없습니다.")
        return

    st.dataframe(
        [{"ID": h["id"], "이름": h["name"], "소유자": h["owner"], "실행": h["agent_name"] or "🤝 멀티 에이전트",
          "주소": h["path"], "토큰": f"…{h['token_hint']}", "분당 한도": h["max_per_minute"],
          "쓰기 도구": "차단" if h["block_write_tools"] else "⚠️ 승인 없이 실행",
          "마지막 수신": h["last_event_local"] or "—", "상태": "사용" if h["enabled"] else "⏸ 중지"} for h in hooks],
        hide_index=True, width="stretch",
    )
    by_id = {h["id"]: h for h in hooks}
    hid = st.selectbox("웹훅 선택", list(by_id), format_func=lambda i: f"#{i} {by_id[i]['name']} ({by_id[i]['owner']})")
    h = by_id[hid]
    if h["is_mine"]:
        st.markdown(f"**수신 주소**: `POST {api.BACKEND_URL}{h['path']}` · 헤더 `X-Webhook-Token` · `?wait=true` 면 결과까지 대기")
        st.caption(f"요청 내용: {h['prompt_template']}")
    else:
        st.caption("다른 사람의 웹훅입니다. 관리자는 사용/중지·삭제만 할 수 있고, 요청 내용과 실행 결과는 소유자만 봅니다.")

    c1, c2, c3 = st.columns(3)
    if c1.button("⏸ 중지" if h["enabled"] else "▶ 사용", width="stretch"):
        try:
            api.update_webhook(hid, {"enabled": not h["enabled"]})
            st.rerun()
        except api.ApiError as e:
            show_error(e)
    if h["is_mine"] and c2.button("🔑 토큰 재발급", width="stretch", help="기존 토큰은 즉시 무효가 됩니다"):
        try:
            st.session_state["new_webhook"] = api.rotate_webhook_token(hid)
            st.rerun()
        except api.ApiError as e:
            show_error(e)
    if c3.button("🗑 삭제", width="stretch"):
        try:
            api.delete_webhook(hid)
            st.rerun()
        except api.ApiError as e:
            show_error(e)

    if h["is_mine"]:
        with st.expander("🧪 시험 실행 (토큰 없이 예시 이벤트로 실제 실행)"):
            raw = st.text_area("이벤트 데이터 (JSON)", json.dumps(SAMPLE, ensure_ascii=False, indent=2), height=180)
            if st.button("보내기", type="primary"):
                try:
                    payload = json.loads(raw)
                except ValueError:
                    st.error("JSON 형식이 아닙니다")
                else:
                    with st.spinner("실행 중입니다..."):
                        try:
                            r = api.test_webhook(hid, payload)
                            st.toast(f"실행 결과: {STATUS_LABELS.get(r['status'], r['status'])}")
                        except api.ApiError as e:
                            show_error(e)

    st.subheader("수신 이력")
    try:
        events = api.webhook_events(hid)
    except api.ApiError as e:
        return show_error(e)
    if not events:
        st.caption("아직 받은 이벤트가 없습니다.")
        return
    st.dataframe(
        [{"수신": e["received_local"], "구분": "시험" if e["trigger"] == "test" else "외부",
          "결과": STATUS_LABELS.get(e["status"], e["status"]), "참여 에이전트": ", ".join(e["agents"]) or "—",
          "크기(B)": e["payload_bytes"], "키": ", ".join(e["payload_keys"]), "토큰": e["tokens"], "IP": e["client_ip"],
          "오류": e["error"] or ""} for e in events],
        hide_index=True, width="stretch",
    )
    latest = events[0]
    if h["is_mine"] and latest["reply_preview"]:
        with st.expander(f"최근 실행 결과 ({latest['received_local']})", expanded=True):
            st.markdown(latest["reply_preview"])
            if latest["orchestration_id"]:
                st.caption(f"협업 과정은 '멀티 에이전트' 메뉴의 작업 #{latest['orchestration_id']} 에서 볼 수 있습니다.")
