"""화면 공통 요소 (라벨, 오류 표시, 메시지 렌더링)."""
import json

import streamlit as st

ROLE_LABELS = {"admin": "관리자", "builder": "제작자", "user": "사용자"}
CLEARANCE_LABELS = {"public": "공개", "internal": "사내", "confidential": "대외비"}
VISIBILITY_LABELS = {"private": "🔒 개인", "department": "👥 부서", "public": "🌐 전체"}
RISK_LABELS = {"low": "낮음", "medium": "중간", "high": "높음"}


def show_error(e: Exception):
    st.error(str(e))


def scope_label(roles: list | None, departments: list | None) -> str:
    """도구 사용 권한을 사람이 읽는 문장으로."""
    parts = []
    if roles:
        parts.append(" · ".join(ROLE_LABELS.get(r, r) for r in roles) + " 만")
    if departments:
        parts.append(" · ".join(departments) + " 만")
    return " / ".join(parts) or "모든 사용자"


def render_messages(messages: list[dict]):
    results = {m["tool_call_id"]: m["content"] for m in messages if m["role"] == "tool"}
    for m in messages:
        if m["role"] == "user":
            with st.chat_message("user"):
                st.markdown(m["content"])
        elif m["role"] == "assistant":
            with st.chat_message("assistant"):
                for tc in m.get("tool_calls") or []:
                    fn = tc["function"]
                    with st.expander(f"🔧 도구 호출: {fn['name']}"):
                        try:
                            st.json(json.loads(fn["arguments"] or "{}"))
                        except ValueError:
                            st.code(fn["arguments"])
                        st.text(results.get(tc["id"], "(결과 없음)"))
                if m["content"]:
                    st.markdown(m["content"])
