"""MOCK 데이터 플랫폼 시험 화면 (mock 모드 전용).

에이전트가 데이터를 가져오는 MOCK 데이터 플랫폼(:9203)을 직접 다뤄 권한 시나리오를 시험한다.
- 조회 시험·사용자 비교: 고른 사용자 신원으로 서비스를 실제 호출 (서명은 데이터 플랫폼이 직접 → 화면은 비밀값을 모름)
- 문서: 포털과 같은 올리기·삭제 / 권한(IAM) 편집·초기화 / 판단 기록 / 원본 데이터
에이전트 플랫폼(백엔드)을 거치지 않으며, 플랫폼은 이 데이터를 저장하지 않는다.
"""
import pandas as pd
import streamlit as st

import api
from ui_common import show_error

LEVELS = {"public": "공개", "internal": "사내", "confidential": "대외비", "secret": "극비"}
STATUS = {"active": "정상", "suspended": "⛔ 정지"}
SERVICE_LABELS = {"hr": "인사정보", "sales": "영업 실적", "documents": "문서", "customers": "고객 정보"}


def result_badge(status: int) -> str:
    return {200: "✅ 200 허용", 401: "🔐 401 신원 없음·위조", 403: "⛔ 403 거부", 404: "❔ 404 없음"}.get(status, f"⚠️ {status}")


def summarize(res: dict) -> str:
    """응답을 한 줄로: 거부면 정책·사유, 허용이면 적용 정책 + 목록 건수·숨김 항목."""
    status, body = res["status"], res["body"]
    if status >= 400:
        detail = body.get("detail") if isinstance(body, dict) else body
        if isinstance(detail, dict):
            return f"{detail.get('policy', '')} {detail.get('reason', '')}".strip()
        return str(detail)[:150]
    if not isinstance(body, dict):
        return str(body)[:150]
    parts = []
    if isinstance(body.get("_access"), dict):
        parts.append(f"{body['_access'].get('policy', '')}: {body['_access'].get('reason', '')}")
    parts += [f"{k} {len(v)}건" for k, v in body.items() if isinstance(v, list) and not k.startswith("_")]
    for v in body.values():
        if isinstance(v, dict) and v.get("hidden_fields"):
            parts.append(f"숨김 항목: {', '.join(v['hidden_fields'])}")
    return " · ".join(parts) or "응답 받음"


def op_picker(catalog: list[dict], key: str) -> tuple[str, str, dict] | None:
    """서비스·API 를 고르고 입력값을 받는다 → (서비스, 경로(경로 변수 채움), 쿼리)."""
    c1, c2 = st.columns([1, 3])
    service = c1.selectbox("서비스", list(SERVICE_LABELS), format_func=lambda s: f"{SERVICE_LABELS[s]} ({s})",
                           key=f"{key}_svc")
    ops = [o for o in catalog if o["service"] == service]
    op = c2.selectbox("API", ops, format_func=lambda o: f"{o['path']} — {o['summary']}", key=f"{key}_op")
    if not op:
        return None
    path, query = op["path"], {}
    if op["params"]:
        cols = st.columns(min(len(op["params"]), 3))
        for i, p in enumerate(op["params"]):
            value = cols[i % len(cols)].text_input(
                f"{p['name']}{' *' if p['required'] or p['in'] == 'path' else ''}", key=f"{key}_{service}_{p['name']}",
                help=p["description"] or None)
            if p["in"] == "path":
                path = path.replace("{" + p["name"] + "}", value.strip())
            else:
                query[p["name"]] = value.strip()
    if "{" in path:
        st.caption("경로 값(*)을 입력하세요.")
        return None
    return service, path, query


def tab_call(dp_user: str, catalog: list[dict]):
    st.caption("고른 사용자로 데이터 플랫폼 API 를 실제로 호출합니다. 에이전트가 커넥터로 호출할 때와 **같은 권한 판단**을 거치고 "
               "판단 기록에 남습니다(발급자 `dp-console`).")
    if st.button("🔎 이 사용자의 서비스별 권한 요약 (my-access 4개)"):
        rows = []
        for s in SERVICE_LABELS:
            try:
                r = api.dp_call(dp_user, s, "/my-access")
            except api.ApiError as e:
                return show_error(e)
            rows.append({"서비스": SERVICE_LABELS[s], "결과": result_badge(r["status"]),
                         "권한 범위": summarize(r) if r["status"] >= 400 else
                         ", ".join(f"{k}: {v}" for k, v in r["body"].items()
                                   if k not in ("user", "note") and not k.startswith("_"))[:300]})
        st.dataframe(rows, hide_index=True, width="stretch")
    picked = op_picker(catalog, "call")
    no_identity = st.checkbox("신원 토큰 없이 호출 (401 시험: 플랫폼을 거치지 않은 직접 호출)")
    if picked and st.button("▶ 호출", type="primary"):
        try:
            r = api.dp_call("" if no_identity else dp_user, *picked)
        except api.ApiError as e:
            return show_error(e)
        (st.success if r["status"] < 400 else st.error)(f"{result_badge(r['status'])} · {r['elapsed_ms']}ms — {summarize(r)}")
        st.json(r["body"])


def tab_compare(users: dict, catalog: list[dict]):
    st.caption("같은 API 를 **모든 사용자**로 호출해 결과를 나란히 봅니다. 같은 에이전트·같은 도구라도 사람마다 결과가 다른 것을 확인할 때 씁니다.")
    picked = op_picker(catalog, "cmp")
    if picked and st.button("▶ 모든 사용자로 호출", type="primary"):
        rows = []
        for u, info in users.items():
            try:
                r = api.dp_call(u, *picked)
            except api.ApiError as e:
                return show_error(e)
            rows.append({"사용자": u, "이름": info["name"], "부서": info["department"], "직책": info["title"],
                         "등급": LEVELS.get(info["clearance"], info["clearance"]), "역할": ", ".join(info.get("roles") or []),
                         "결과": result_badge(r["status"]), "내용": summarize(r)})
        st.dataframe(rows, hide_index=True, width="stretch")


def tab_documents(dp_user: str):
    st.caption(f"데이터 플랫폼 문서 포털과 같은 기능입니다 ([포털 열기]({api.DATA_PORTAL_URL})). 올리기 규칙: 회사 공용 컬렉션은 문서 관리자, "
               "부서 컬렉션은 그 부서, 내 열람 등급 이하만.")
    try:
        me = api.dp_portal_me(dp_user)
    except api.ApiError as e:
        return show_error(e)
    st.dataframe([{"컬렉션": c["id"], "이름": c["name"], "올리기": "✅" if c["can_upload"] else f"— {c['upload_rule']}"}
                  for c in me["collections"]], hide_index=True, width="stretch")
    uploadable = [c for c in me["collections"] if c["can_upload"]]
    with st.expander("⬆ 문서 올리기", expanded=False):
        if not uploadable:
            st.info("이 사용자는 올릴 수 있는 컬렉션이 없습니다.")
        else:
            with st.form("dp_upload", clear_on_submit=True):
                c1, c2 = st.columns(2)
                col = c1.selectbox("컬렉션", uploadable, format_func=lambda c: c["name"])
                cls = c2.selectbox("보안 등급 (내 등급 이하)", me["levels"], format_func=lambda l: LEVELS.get(l, l),
                                   index=me["levels"].index("internal") if "internal" in me["levels"] else 0)
                title = c1.text_input("제목 (비우면 파일 이름)")
                depts = c2.text_input("부서 한정 (쉼표, 비우면 등급만 적용)", value=col.get("owner_department") or "")
                file = st.file_uploader("파일", type=[e.lstrip(".") for e in me["allowed_ext"]])
                if st.form_submit_button("올리기", type="primary") and file:
                    try:
                        r = api.dp_upload(dp_user, col["id"], title or file.name, cls, depts, file.name, file.getvalue())
                        st.success(f"{r['document']['doc_id']} 올림 — 본문 {r['characters']:,}자, 조각 {r['chunks']}개")
                    except api.ApiError as e:
                        show_error(e)
    docs = me["documents"]
    st.markdown(f"**이 사용자가 볼 수 있는 문서 {len(docs)}개**")
    st.dataframe([{"ID": d["doc_id"], "제목": d["title"], "컬렉션": d["collection"],
                   "등급": LEVELS.get(d["classification"], d["classification"]), "부서 한정": ", ".join(d["departments"] or []),
                   "올린 사람": d["uploaded_by"] or "(기본)"} for d in docs], hide_index=True, width="stretch")
    deletable = [d["doc_id"] for d in docs if d["can_delete"]]
    if deletable:
        c1, c2 = st.columns([3, 1])
        target = c1.selectbox("삭제할 문서 (올린 사람·문서 관리자)", deletable)
        if c2.button("🗑 삭제", width="stretch"):
            try:
                api.dp_delete_doc(dp_user, target)
                st.rerun()
            except api.ApiError as e:
                show_error(e)


def tab_iam():
    st.caption("데이터 권한의 원천(IAM)입니다. 바꾸면 **다음 요청부터 바로** 에이전트 답변에도 반영됩니다. "
               "시험이 끝나면 '기본 시나리오로 초기화'를 누르세요 (E2E 테스트도 시작할 때 초기화합니다).")
    try:
        iam = api.dp_iam()
    except api.ApiError as e:
        return show_error(e)
    if iam["edited"]:
        st.warning("✏️ 기본 시나리오에서 바뀐 권한이 적용 중입니다.")
    users = iam["users"]
    udf = pd.DataFrame([{"아이디": u, "이름": i["name"], "부서": i["department"], "직책": i["title"],
                         "열람 등급": i["clearance"], "역할": ", ".join(i.get("roles") or []), "상태": i["status"],
                         "시나리오": i.get("_시나리오", "")} for u, i in users.items()])
    edited_users = st.data_editor(
        udf, hide_index=True, width="stretch", key="iam_users", disabled=["아이디", "시나리오"],
        column_config={
            "열람 등급": st.column_config.SelectboxColumn(options=list(LEVELS), required=True),
            "상태": st.column_config.SelectboxColumn(options=["active", "suspended"], required=True),
            "역할": st.column_config.TextColumn(help="쉼표 구분. 예: sales_manager, sales_staff, hr_officer, doc_admin"),
        })
    st.markdown("**고객 정보 접근 승인** (목적·기간 한정, pii = 개인정보 원문 열람)")
    gdf = pd.DataFrame(iam.get("grants") or [], columns=["user", "dataset", "purpose", "expires", "pii"])
    edited_grants = st.data_editor(
        gdf, hide_index=True, width="stretch", num_rows="dynamic", key="iam_grants",
        column_config={"user": st.column_config.SelectboxColumn("사용자", options=list(users), required=True),
                       "dataset": st.column_config.SelectboxColumn("데이터셋", options=["customers"], required=True),
                       "purpose": st.column_config.TextColumn("목적", required=True),
                       "expires": st.column_config.TextColumn("만료일 (YYYY-MM-DD)", required=True),
                       "pii": st.column_config.CheckboxColumn("개인정보 원문", default=False)})
    c1, c2 = st.columns(2)
    if c1.button("💾 권한 저장 (바로 적용)", type="primary", width="stretch"):
        new_users = {}
        for row in edited_users.to_dict("records"):
            base = users[row["아이디"]]
            new_users[row["아이디"]] = {**base, "name": row["이름"], "department": row["부서"], "title": row["직책"],
                                       "clearance": row["열람 등급"], "status": row["상태"],
                                       "roles": [r.strip() for r in str(row["역할"] or "").split(",") if r.strip()]}
        grants = [{k: (v is True if k == "pii" else str(v)) for k, v in g.items()}  # 새 행의 빈 값(NaN)은 False
                  for g in edited_grants.to_dict("records") if g.get("user")]
        try:
            api.dp_save_iam(new_users, grants)
            st.success("저장했습니다. 다음 요청부터 적용됩니다.")
        except api.ApiError as e:
            show_error(e)
    if c2.button("↩ 기본 시나리오로 초기화", width="stretch"):
        try:
            api.dp_reset_iam()
            for k in ("iam_users", "iam_grants"):
                st.session_state.pop(k, None)
            st.rerun()
        except api.ApiError as e:
            show_error(e)


def tab_decisions(users: dict):
    st.caption("데이터 플랫폼이 내린 모든 허용·거부 판단입니다 (최신순, 메모리 1000건). 에이전트 경유 호출은 발급자 `agent-platform`과 "
               "경유 에이전트 ID 가 함께 남습니다.")
    c1, c2, c3, c4 = st.columns(4)
    user = c1.selectbox("사용자", ["", *users], format_func=lambda u: u or "(전체)", key="dec_user")
    service = c2.selectbox("서비스", ["", *SERVICE_LABELS, "portal"], format_func=lambda s: SERVICE_LABELS.get(s, s) or "(전체)",
                           key="dec_svc")
    decision = c3.selectbox("판단", ["", "allow", "deny"], format_func=lambda d: {"": "(전체)", "allow": "허용", "deny": "거부"}[d],
                            key="dec_dec")
    limit = c4.number_input("건수", 10, 1000, 100, step=10, key="dec_limit")
    try:
        rows = api.dp_decisions(user=user, service=service, decision=decision, limit=limit)
    except api.ApiError as e:
        return show_error(e)
    st.dataframe([{"시각": r["time"], "사용자": r["user"], "서비스": r["service"], "API": r["endpoint"],
                   "판단": "✅ 허용" if r["decision"] != "deny" else "⛔ 거부", "정책": r["policy"], "사유": r["reason"],
                   "발급자": r.get("issuer") or "", "경유 에이전트": r.get("via_agent_id")} for r in rows],
                 hide_index=True, width="stretch")
    if st.button("🧹 판단 기록 비우기"):
        api.dp_clear_decisions()
        st.rerun()


def tab_raw():
    st.caption("권한과 상관없는 **원본 전체**입니다. 사용자별로 무엇이 보이고 숨는지 비교할 때 쓰세요 (MOCK 가짜 데이터).")
    try:
        raw = api.dp_raw()
    except api.ApiError as e:
        return show_error(e)
    for key, label in (("employees", "인사정보"), ("deals", "영업 건"), ("customers", "고객"), ("documents", "문서")):
        with st.expander(f"{label} ({len(raw[key])}건)", expanded=key == "employees"):
            st.dataframe(pd.DataFrame(raw[key]), hide_index=True, width="stretch")


def page_data_platform(me: dict):
    st.header("🧪 데이터 플랫폼 (MOCK)")
    st.caption("에이전트가 데이터를 가져오는 **MOCK 데이터 플랫폼**을 직접 시험하는 화면입니다 (mock 모드 전용, 실제 데이터 플랫폼에는 없는 기능). "
               "데이터 권한은 여기의 IAM(소속·등급·역할·승인)으로 판단하며, 에이전트 플랫폼은 이 데이터를 저장하지 않습니다.")
    try:
        overview = api.dp_overview()
        catalog = api.dp_catalog()
    except api.ApiError as e:
        return show_error(e)
    users = overview["users"]
    names = list(users)
    dp_user = st.selectbox(
        "시험할 데이터 플랫폼 사용자", names, index=names.index(me["username"]) if me["username"] in names else 0,
        format_func=lambda u: f"{u} — {users[u]['name']} · {users[u]['department']} {users[u]['title']} · "
                              f"{LEVELS.get(users[u]['clearance'], users[u]['clearance'])} · {STATUS.get(users[u]['status'], users[u]['status'])}",
        help="기본은 지금 로그인한 플랫폼 사용자와 같은 아이디입니다")
    if users[dp_user].get("scenario"):
        st.info(f"**시나리오**: {users[dp_user]['scenario']}")
    tabs = st.tabs(["조회 시험", "사용자 비교", "문서", "권한(IAM) 편집", "판단 기록", "원본 데이터"])
    with tabs[0]:
        tab_call(dp_user, catalog)
    with tabs[1]:
        tab_compare(users, catalog)
    with tabs[2]:
        tab_documents(dp_user)
    with tabs[3]:
        tab_iam()
    with tabs[4]:
        tab_decisions(users)
    with tabs[5]:
        tab_raw()
