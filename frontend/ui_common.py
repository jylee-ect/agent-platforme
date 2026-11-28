"""화면 공통 요소 (라벨, 오류 표시, 메시지 렌더링)."""
import json

import streamlit as st

ROLE_LABELS = {"admin": "관리자", "builder": "제작자", "user": "사용자"}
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


FILE_TOOLS = ("create_word_document", "create_excel_file")
FILE_ICONS = {"docx": "📄", "xlsx": "📊"}
FILE_MIME = {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
             "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


@st.cache_data(ttl=600, show_spinner=False, max_entries=200)
def _file_bytes(file_id: int, username: str) -> bytes:
    # username 은 캐시 구분용 (다른 사람 화면에 남의 파일이 캐시로 나가지 않게). 권한 확인은 백엔드가 한다
    import api
    return api.download_file(file_id)


def file_buttons(files: list[dict], key: str):
    """에이전트가 만든 파일 다운로드 버튼."""
    for f in files:
        try:
            data = _file_bytes(f["id"], st.session_state.get("username", ""))
        except Exception as e:  # 지워진 파일 등
            st.caption(f"{FILE_ICONS.get(f['kind'], '📎')} {f['filename']} — {e}")
            continue
        st.download_button(f"{FILE_ICONS.get(f['kind'], '📎')} {f['filename']} 내려받기", data, file_name=f["filename"],
                           mime=FILE_MIME.get(f["kind"]), key=f"dl_{key}_{f['id']}")


def _file_from_result(result: str | None) -> dict | None:
    try:
        r = json.loads(result or "")
        return {"id": r["file_id"], "filename": r["filename"], "kind": r["kind"]}
    except (ValueError, KeyError, TypeError):
        return None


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
                        st.text(results.get(tc["id"], "(승인 대기 중)"))
                made = [f for tc in m.get("tool_calls") or [] if tc["function"]["name"] in FILE_TOOLS
                        and (f := _file_from_result(results.get(tc["id"])))]
                file_buttons(made, f"m{m['id']}")
                if m["content"]:
                    st.markdown(m["content"])
                if m.get("run_id"):
                    run_footer(m["run_id"], f"m{m['id']}")


# ---------- 실행 추적 · 피드백 ----------

EVENT_LABELS = {"llm": "🧠 모델", "tool": "🔧 도구", "approval": "✋ 승인", "delegate": "🤝 위임"}


def show_trace(run_id: int):
    import api
    try:
        t = api.get_run(run_id)
    except api.ApiError as e:
        return show_error(e)
    st.caption(f"실행 #{t['id']} · {t['status']} · {(t['elapsed_ms'] or 0) / 1000:.1f}초 · "
               f"토큰 입력 {t['prompt_tokens']:,} / 출력 {t['completion_tokens']:,} · 모델 {t['model'] or '-'}")
    rows = []
    for e in t["events"]:
        what = (e.get("tool") or e.get("agent_name") or ", ".join(e.get("tool_calls") or []) or "답변")
        detail = e.get("result_preview") or e.get("task") or ""
        rows.append({"단계": EVENT_LABELS.get(e["kind"], e["kind"]), "대상": what,
                     "결과": e.get("outcome") or e.get("status") or "", "시간(ms)": e.get("elapsed_ms"),
                     "토큰": (e.get("prompt_tokens") or 0) + (e.get("completion_tokens") or 0) or e.get("tokens") or None,
                     "내용": str(detail)[:200]})
    st.dataframe(rows, hide_index=True, width="stretch")
    if t["error"]:
        st.error(t["error"])


def run_footer(run_id: int, key: str):
    """답변 아래 👍/👎 피드백과 실행 추적 보기."""
    import api
    c1, c2, c3 = st.columns([1, 1, 10])
    if c1.button("👍", key=f"up_{key}", help="도움이 됐어요"):
        try:
            api.send_feedback(run_id, 1)
            st.toast("의견 감사합니다 👍")
        except api.ApiError as e:
            show_error(e)
    if c2.button("👎", key=f"down_{key}", help="아쉬워요 (이유를 남길 수 있어요)"):
        st.session_state[f"fb_{key}"] = True
    show = c3.toggle("🔍 실행 추적", key=f"trace_{key}")
    if st.session_state.get(f"fb_{key}"):
        with st.form(f"fb_form_{key}"):
            comment = st.text_input("무엇이 아쉬웠나요? (관리자에게 공개되며 개선에 쓰입니다)")
            if st.form_submit_button("👎 보내기"):
                try:
                    api.send_feedback(run_id, -1, comment or None)
                    st.session_state.pop(f"fb_{key}")
                    st.toast("의견 감사합니다. 개선에 반영하겠습니다.")
                except api.ApiError as e:
                    show_error(e)
    if show:
        show_trace(run_id)


def show_stream(events) -> dict | None:
    """스트리밍 이벤트를 화면에 그리고 최종 결과(done)를 돌려준다. 글자는 바로바로, 도구·위임 진행은 상태 상자에."""
    import api
    done: dict | None = None
    status = st.status("작업 중입니다...", expanded=False)

    def text():
        nonlocal done
        for ev in events:
            kind = ev["type"]
            if kind == "delta":
                yield ev["text"]
            elif kind == "tool_start":
                status.update(label=f"🔧 {ev['tool']} 실행 중...")
            elif kind == "tool_end":
                status.write(f"🔧 {ev['tool']} — {ev['outcome']} ({ev['elapsed_ms'] / 1000:.1f}초)")
            elif kind == "step_start":
                s = ev["step"]
                status.update(label=f"🤝 {s['agent_name'] or '?'} 에게 맡기는 중...")
                status.write(f"🤝 {s['agent_name'] or '(사용할 수 없는 에이전트)'} ← {s['task'][:80]}")
            elif kind == "step_done":
                s = ev["step"]
                status.write(f"   {'✅' if s['status'] == 'success' else '⚠️'} {s['agent_name'] or '?'} 완료 "
                             f"({s['elapsed_ms'] / 1000:.1f}초)")
            elif kind == "approval_required":
                status.update(label="✋ 실행 전 승인이 필요합니다", state="complete")
            elif kind == "error":
                status.update(label="오류", state="error")
                raise api.ApiError(f"[{ev['status']}] {ev['detail']}", ev["status"])
            elif kind == "done":
                done = ev

    st.write_stream(text())
    if done and done.get("status") != "awaiting_approval":
        status.update(label="완료", state="complete")
    return done
