"""관리자 → 개인별 권한: 사용자 1명의 도구 권한(개인 허용·차단), 토큰 한도, 볼 수 있는 에이전트."""
import pandas as pd
import streamlit as st

import api
from ui_common import ROLE_LABELS, VISIBILITY_LABELS, scope_label, show_error

OVERRIDE_LABELS = {None: "기본 (규칙 따름)", "allow": "✅ 허용", "deny": "🚫 차단"}
OVERRIDE_VALUES = {v: k for k, v in OVERRIDE_LABELS.items()}


def admin_permissions():
    st.caption("사용자 1명에게 **실제로 적용되는** 권한입니다. 우선순위: 도구 사용 중지 > 개인 차단 > 개인 허용 > 역할·부서 규칙.")
    try:
        users = api.list_users()
    except api.ApiError as e:
        return show_error(e)
    by_id = {u["id"]: u for u in users}
    uid = st.selectbox("사용자", list(by_id), key="perm_user",
                       format_func=lambda i: f"{by_id[i]['display_name'] or by_id[i]['username']} ({by_id[i]['username']} · "
                                             f"{ROLE_LABELS[by_id[i]['role']]} · {by_id[i]['department'] or '-'})")
    try:
        p = api.user_permissions(uid)
    except api.ApiError as e:
        return show_error(e)
    u = p["user"]
    c = st.columns(3)
    c[0].metric("역할", ROLE_LABELS[u["role"]])
    c[1].metric("부서", u["department"] or "-")
    c[2].metric("상태", "활성" if u["is_active"] else "비활성")
    st.caption("데이터·문서 열람 권한은 이 화면이 아니라 데이터 플랫폼에서 관리합니다. 여기서는 기능(도구) 사용 권한과 토큰 한도만 다룹니다.")

    st.subheader("도구 권한")
    rows = [{"도구": t["name"],
             "정책 (역할·부서)": scope_label(t["policy_scope"]["allowed_roles"], t["policy_scope"]["allowed_departments"])
             + ("" if t["policy_scope"]["enabled"] else " · ⛔ 사용 중지"),
             "개인 설정": OVERRIDE_LABELS[t["override"]],
             "결과": "✅ 사용 가능" if t["can_use"] else f"🚫 {t['denial_reason']}"} for t in p["tools"]]
    edited = st.data_editor(
        pd.DataFrame(rows), key=f"perm_tools_{uid}", hide_index=True, width="stretch",
        disabled=["도구", "정책 (역할·부서)", "결과"],
        column_config={"개인 설정": st.column_config.SelectboxColumn(options=list(OVERRIDE_VALUES), required=True)},
    )
    changes = [(r["도구"], OVERRIDE_VALUES[r["개인 설정"]]) for r, before in zip(edited.to_dict("records"), rows)
               if r["개인 설정"] != before["개인 설정"]]
    if st.button(f"도구 권한 저장 ({len(changes)}건 변경)", type="primary", disabled=not changes):
        try:
            for tool, effect in changes:
                api.set_tool_override(uid, tool, effect)
            st.rerun()
        except api.ApiError as e:
            show_error(e)

    st.subheader("일일 토큰 한도")
    used, limit = p["tokens_today"], p["effective_token_limit"]
    source = "개별 한도" if p["token_limit_source"] == "user" else "전체 기본값"
    if limit:
        st.progress(min(1.0, used / limit), text=f"오늘 {used:,} / {limit:,} ({source})")
    else:
        st.caption(f"오늘 {used:,} (한도 없음 · {source})")
    with st.form(f"perm_limit_{uid}"):
        c1, c2 = st.columns(2)
        own = c1.checkbox("개별 한도 지정", value=u["daily_token_limit"] is not None, help="해제하면 전체 기본값을 따릅니다")
        value = c2.number_input("개별 한도 (0 = 무제한)", 0, 100_000_000, u["daily_token_limit"] or 0, step=10_000)
        if st.form_submit_button("한도 저장"):
            try:
                api.update_user(uid, {"daily_token_limit": int(value) if own else None})
                st.rerun()
            except api.ApiError as e:
                show_error(e)

    st.subheader(f"볼 수 있는 에이전트 ({len(p['agents'])})")
    st.dataframe([{"에이전트": a["name"], "공개 범위": VISIBILITY_LABELS.get(a["visibility"], a["visibility"]),
                   "볼 수 있는 이유": a["via"]} for a in p["agents"]], hide_index=True, width="stretch")
