"""관리자 → 커넥터: 외부 시스템(MCP 서버, REST API)을 등록하면 그 기능이 플랫폼 도구가 된다."""
import streamlit as st

import api
from ui_common import RISK_LABELS, ROLE_LABELS, scope_label, show_error

TYPE_LABELS = {"openapi": "REST API (OpenAPI 명세)", "mcp": "MCP 서버"}
STATUS_LABELS = {"ok": "✅ 연결됨", "error": "❌ 오류", "never": "— 미확인"}


def connector_form(departments: list[str]) -> dict | None:
    kind = st.radio("유형", list(TYPE_LABELS), format_func=TYPE_LABELS.get, horizontal=True, key="conn_type")
    with st.form("create_connector", clear_on_submit=False):
        c1, c2 = st.columns(2)
        name = c1.text_input("이름 (도구 이름 앞에 붙음)", placeholder="예) access, itsm",
                             help="영문 소문자로 시작, 소문자·숫자·_ 2~30자. 도구는 '<이름>__<기능>' 으로 등록됩니다")
        display_name = c2.text_input("표시 이름", placeholder="예) 출입관리 시스템")
        description = st.text_input("설명", placeholder="어떤 시스템인지 (자동 라우팅·에이전트 제작자가 참고)")
        if kind == "openapi":
            url = st.text_input("OpenAPI 명세 주소 (JSON)", placeholder="http://127.0.0.1:9202/openapi.json")
            base_url = st.text_input("실제 호출 주소 (비우면 명세에서 자동)", placeholder="http://127.0.0.1:9202")
            allow_write = st.checkbox("데이터를 바꾸는 API(POST·PUT·PATCH·DELETE)도 가져오기",
                                      help="가져온 쓰기 도구는 위험 '높음'·관리자만으로 등록됩니다")
        else:
            url = st.text_input("MCP 서버 주소 (Streamable HTTP)", placeholder="http://127.0.0.1:9201/mcp")
            base_url, allow_write = "", False
        st.markdown("**인증** — 비밀값은 저장하지 않고, 서버 환경변수 이름만 등록합니다")
        c1, c2, c3 = st.columns(3)
        auth_header = c1.text_input("헤더 이름", placeholder="Authorization 또는 X-API-Token")
        auth_prefix = c2.text_input("값 접두어", placeholder='예) "Bearer " (없으면 비움)')
        secret_env = c3.text_input("비밀값 환경변수 이름", placeholder="예) ACCESS_API_TOKEN")
        forward_user = st.checkbox("요청자 아이디·부서를 헤더로 전달 (X-Forwarded-User / X-Forwarded-Department)", value=True,
                                   help="참고용 헤더입니다. 누구나 꾸며 보낼 수 있으므로 데이터 권한 판단에는 아래 서명 토큰을 쓰세요")
        identity_env = st.text_input("요청자 신원 서명 비밀값 환경변수 이름 (데이터 플랫폼 연동 시)",
                                     placeholder="예) MOCK_DP_IDENTITY_SECRET",
                                     help="지정하면 요청자 신원을 서명 토큰(X-Platform-Identity, JWT HS256)으로 보냅니다. "
                                          "데이터 플랫폼이 서명을 검증하고 자기 권한 정보로 데이터 접근을 판단합니다")
        st.markdown("**새로 찾은 도구의 기본 사용 권한** — 등록 후 '도구 권한' 탭에서 도구별로 바꿀 수 있습니다")
        c1, c2, c3 = st.columns(3)
        risk = c1.selectbox("위험 등급", list(RISK_LABELS), index=1, format_func=RISK_LABELS.get)
        roles = c2.multiselect("허용 역할 (비우면 전체)", list(ROLE_LABELS), format_func=ROLE_LABELS.get)
        depts = c3.multiselect("허용 부서 (비우면 전체)", departments, accept_new_options=True)
        if not st.form_submit_button("등록하고 연결 시험", type="primary"):
            return None
    if not (name.strip() and display_name.strip() and url.strip()):
        st.warning("이름, 표시 이름, 주소를 입력하세요.")
        return None
    return {"name": name.strip(), "display_name": display_name.strip(), "description": description, "type": kind,
            "url": url.strip(), "base_url": base_url.strip() or None, "allow_write": allow_write,
            "auth_header": auth_header.strip() or None, "auth_prefix": auth_prefix or None,
            "secret_env": secret_env.strip() or None, "forward_user": forward_user,
            "identity_secret_env": identity_env.strip() or None, "default_risk": risk,
            "default_roles": roles or None, "default_departments": depts or None}


APPROVAL_LABELS = {"pending": "⏳ 승인 대기", "approved": "✅ 승인", "rejected": "⛔ 반려"}
REVIEW_LABELS = {"approved": "✅", "pending": "⏳ 검토 대기", "rejected": "⛔ 반려"}


def allowed_hosts_editor():
    with st.expander("🌐 허용 주소 목록 (커넥터가 연결할 수 있는 호스트)"):
        st.caption("목록에 없는 호스트는 등록할 수 없고, 등록된 커넥터도 목록에서 빠지면 즉시 호출이 막힙니다. "
                   "한 줄에 하나, `*.example.com` = 하위 도메인 전체.")
        try:
            hosts = api.allowed_hosts()
        except api.ApiError as e:
            return show_error(e)
        with st.form("allowed_hosts"):
            text = st.text_area("호스트", "\n".join(hosts), height=110)
            if st.form_submit_button("저장"):
                try:
                    api.set_allowed_hosts([h.strip() for h in text.splitlines() if h.strip()])
                    st.toast("저장했습니다")
                except api.ApiError as e:
                    show_error(e)


def approval_box(c: dict, me: dict):
    """승인 대기 커넥터: 관리자(요청자 제외)가 도구 목록·설명을 보고 승인·반려."""
    st.warning(f"⏳ **승인 대기** — 요청: {c['requested_by']}. 아래 '가져온 기능'의 도구 이름·설명을 확인하세요. "
               "승인하면 지금 보이는 도구가 등록됩니다.")
    if me["role"] != "admin":
        st.caption("관리자가 승인하면 도구로 등록됩니다.")
        return
    if c["requested_by"] == me["username"]:
        st.info("요청한 사람은 승인할 수 없습니다. 다른 관리자에게 승인을 요청하세요 (2인 통제).")
        return
    with st.form(f"approve_{c['id']}"):
        note = st.text_input("승인·반려 사유 (선택)")
        c1, c2 = st.columns(2)
        ok = c1.form_submit_button("✅ 승인 (도구 등록)", type="primary", width="stretch")
        no = c2.form_submit_button("⛔ 반려", width="stretch")
    if ok or no:
        try:
            (api.approve_connector if ok else api.reject_connector)(c["id"], note or None)
            st.rerun()
        except api.ApiError as e:
            show_error(e)


def tool_review_box(c: dict):
    pending = [t for t in c["tools"] if t["review"] == "pending"]
    if not pending:
        return
    st.warning(f"⏳ 새로 생기거나 설명이 바뀐 도구 {len(pending)}개가 검토를 기다립니다. 승인하기 전에는 등록되지 않습니다. "
               "설명에 '이전 지시 무시', '다른 도구 실행' 같은 지시문이 숨어 있지 않은지 확인하세요.")
    for t in pending:
        with st.container(border=True):
            st.markdown(f"**{t['original_name']}** ({'조회' if t['read_only'] else '⚠️ 변경'})")
            st.text(t["description"])
            if t["input_schema"]:
                st.json(t["input_schema"], expanded=False)
    with st.form(f"review_{c['id']}"):
        names = [t["original_name"] for t in pending]
        approve = st.multiselect("승인할 도구", names)
        reject = st.multiselect("반려할 도구", names)
        if st.form_submit_button("검토 결과 저장", type="primary"):
            try:
                api.review_connector_tools(c["id"], approve, [n for n in reject if n not in approve])
                st.rerun()
            except api.ApiError as e:
                show_error(e)


def page_connectors(me: dict):
    admin = me["role"] == "admin"
    st.header("🔌 커넥터")
    st.caption("사내 시스템(MCP 서버 또는 OpenAPI 명세가 있는 REST API)을 등록하면 그 기능을 자동으로 읽어 **플랫폼 도구**로 만듭니다. "
               "만들어진 도구는 내장 도구와 똑같이 도구 권한·개인별 권한·감사 로그·멀티 에이전트가 적용됩니다. "
               "**데이터 접근 권한은 데이터 플랫폼이 판단**하므로, 데이터 플랫폼 커넥터는 허용 역할·부서를 비워 두고 "
               "서명 토큰으로 요청자 신원만 전달하세요.  \n"
               "**등록 절차**: 제작자·관리자가 요청 → **요청자가 아닌 관리자**가 도구 목록·설명을 확인하고 승인 → 도구 등록. "
               "이후 설명이 바뀌거나 새로 생긴 도구는 관리자 검토 후 등록됩니다.")
    try:
        connectors = api.list_connectors()
        departments = api.departments()
    except api.ApiError as e:
        return show_error(e)

    if admin:
        allowed_hosts_editor()
        waiting = [c["display_name"] for c in connectors if c["approval_status"] == "pending"]
        reviews = sum(c["tools_pending_review"] for c in connectors)
        if waiting or reviews:
            st.info(f"처리할 일: 승인 대기 {len(waiting)}건" + (f" ({', '.join(waiting)})" if waiting else "")
                    + f" · 도구 검토 대기 {reviews}개")

    with st.expander("➕ 커넥터 등록 요청", expanded=not connectors):
        data = connector_form(departments)
        if data:
            try:
                c = api.create_connector(data)
                if c["status"] == "ok":
                    st.success(f"'{c['display_name']}' 등록을 요청했습니다 — 기능 {len(c['tools'])}개를 읽었습니다. "
                               "다른 관리자가 승인하면 도구로 등록됩니다.")
                else:
                    st.warning(f"요청했지만 연결에 실패했습니다: {c['status_message']}")
            except api.ApiError as e:
                show_error(e)
            try:
                connectors = api.list_connectors()
            except api.ApiError as e:
                return show_error(e)

    if not connectors:
        st.info("등록된 커넥터가 없습니다. 시연용 MOCK 시스템은 docs/USER_GUIDE.md 의 '커넥터' 절을 참고하세요.")
        return

    st.dataframe(
        [{"이름": c["name"], "표시 이름": c["display_name"], "유형": TYPE_LABELS[c["type"]], "주소": c["url"],
          "승인": APPROVAL_LABELS.get(c["approval_status"], c["approval_status"]), "요청": c["requested_by"] or "—",
          "상태": STATUS_LABELS.get(c["status"], c["status"]), "도구": len(c["tools"]),
          "검토 대기": c["tools_pending_review"] or "",
          "기본 권한": scope_label(c["default_roles"], c["default_departments"]),
          "사용": "사용" if c["enabled"] else "⏸ 중지", "마지막 동기화": c["last_synced_local"] or "—"} for c in connectors],
        hide_index=True, width="stretch",
    )

    by_id = {c["id"]: c for c in connectors}
    cid = st.selectbox("커넥터 선택", list(by_id), format_func=lambda i: f"{by_id[i]['display_name']} ({by_id[i]['name']})")
    c = by_id[cid]
    if c["status"] == "error":
        st.error(f"연결 오류: {c['status_message']}")
    auth = f"{c['auth_header']}: {c['auth_prefix'] or ''}${c['secret_env']}" if c["auth_header"] else "없음"
    secret = {True: "✅ 서버에 설정됨", False: "❌ 서버에 없음", None: ""}[c["secret_configured"]]
    identity = (f"서명 토큰 `${c['identity_secret_env']}` " + ("✅" if c["identity_configured"] else "❌ 서버에 없음")
                if c["identity_secret_env"] else ("헤더만" if c["forward_user"] else "아니오"))
    approved = (f" · 승인: {c['approved_by']} ({c['approved_local']})" if c["approval_status"] == "approved" and c["approved_by"]
                else "")
    st.caption(f"{c['description'] or ''}  \n인증: `{auth}` {secret} · 요청자 전달: {identity}"
               + (f" · 호출 주소: {c['resolved_base_url']}" if c["resolved_base_url"] else "")
               + (" · 쓰기 API 포함" if c["allow_write"] else "") + approved
               + (f"  \n사유: {c['review_note']}" if c["review_note"] else ""))

    if c["approval_status"] == "pending":
        approval_box(c, me)
    elif c["approval_status"] == "rejected":
        st.error(f"⛔ 반려됨 ({c['approved_by']}): {c['review_note'] or '사유 없음'}")
    elif admin:
        tool_review_box(c)

    if admin:
        col = st.columns(4)
        if col[0].button("🔄 다시 불러오기 (연결 시험)", width="stretch"):
            try:
                r = api.sync_connector(cid)
                st.toast(f"{STATUS_LABELS.get(r['status'])} {r['status_message'] or ''}")
                st.rerun()
            except api.ApiError as e:
                show_error(e)
        if col[1].button("⏸ 중지" if c["enabled"] else "▶ 사용", width="stretch",
                         help="중지하면 이 커넥터의 도구가 즉시 모든 에이전트에서 빠집니다"):
            try:
                api.update_connector(cid, {"enabled": not c["enabled"]})
                st.rerun()
            except api.ApiError as e:
                show_error(e)
        if col[2].button("기본 권한을 모든 도구에 적용", width="stretch",
                         help=f"이 커넥터 도구의 권한을 '{scope_label(c['default_roles'], c['default_departments'])}'(으)로 덮어씁니다"):
            try:
                api.apply_connector_defaults(cid)
                st.toast("적용했습니다")
            except api.ApiError as e:
                show_error(e)
        delete = col[3].button("🗑 삭제", width="stretch")
    else:
        delete = c["approval_status"] != "approved" and st.button("🗑 요청 취소", width="stretch")
    if delete:
        try:
            api.delete_connector(cid)
            st.rerun()
        except api.ApiError as e:
            show_error(e)

    st.subheader(f"가져온 기능 ({len(c['tools'])})")
    if c["tools"]:
        st.dataframe(
            [{"플랫폼 도구 이름": t["name"], "원래 이름": t["original_name"],
              "API": f"{t['method']} {t['path']}" if t["method"] else "MCP 도구",
              "종류": "조회" if t["read_only"] else "⚠️ 변경 (실행 전 승인)", "검토": REVIEW_LABELS.get(t["review"], t["review"]),
              "등록": "✅" if t["registered"] else "—", "설명": t["description"]} for t in c["tools"]],
            hide_index=True, width="stretch",
        )
        st.caption("도구별 사용 권한·실행 전 승인은 관리자 → **도구 권한**, 사람별 예외는 **개인별 권한**에서 바꿉니다.")
