r"""Streamlit 화면 스모크 테스트 (브라우저 없이 실행). AUTH_MODE=mock 백엔드를 띄운 상태에서 실행한다.

    .\.venv\Scripts\python.exe tests\ui_smoke.py
"""
from _common import PREFIX, ROOT, Client, check, cleanup, wait_backend
from streamlit.testing.v1 import AppTest

APP = str(ROOT / "frontend" / "app.py")

wait_backend()
admin = Client("admin")
cleanup(admin)
agent = admin.post("/agents", json={"name": PREFIX + "ui", "visibility": "public",
                                    "tools": ["calculator", "get_security_alarm_summary"]}).json()
admin.post("/schedules", json={"name": PREFIX + "ui", "prompt": "1+1?", "schedule_type": "daily", "daily_time": "09:00",
                               "agent_id": agent["id"], "enabled": False})


# 사이드바 위젯 순서: radio[0] = 권한 선택(로그인), radio[1] = 메뉴
def page(at, name):
    at.sidebar.radio[1].set_value(name).run()
    check(not at.exception, f"{name} 화면 렌더링" + (f" — {at.exception[0].value}" if at.exception else ""))


def login(at, username):
    at.sidebar.radio[0].set_value(username).run()
    check(not at.exception and at.session_state["username"] == username, f"{username} 로 로그인")


def chat_agent_select(at, agent_id):
    # 채팅 화면의 사이드바 selectbox 는 '에이전트' 하나
    next(s for s in at.sidebar.selectbox if s.label == "에이전트").set_value(agent_id).run()


try:
    at = AppTest.from_file(APP, default_timeout=180).run()
    labels = " ".join(at.sidebar.radio[0].options)  # AppTest 의 options 는 화면 표시 문구다
    check(not at.exception and at.sidebar.radio[0].value is None and len(at.sidebar.radio[0].options) >= 4
          and all(w in labels for w in ("관리자", "부서A", "부서B")), "로그인 전: 권한 선택 (4명 이상, 미선택)")

    login(at, "admin")
    menu = at.sidebar.radio[1].options
    check(menu[0] == "자동 라우팅" and {"스케줄", "대시보드", "관리자"} <= set(menu), f"관리자 메뉴: {menu}")

    # 자동 라우팅 (첫 화면)
    check(not at.exception and at.header[0].value == "🧭 자동 라우팅", "첫 화면: 자동 라우팅")
    at.chat_input[0].set_value("회사 규정상 보안사고는 몇 분 안에 신고해야 해?").run()
    check(not at.exception and any("선택했습니다" in s.value for s in at.success), "자동 라우팅: 선택 결과 카드 표시")
    texts = " ".join(md.value for m in at.chat_message for md in m.markdown)
    check("30" in texts, "자동 라우팅: 답변 표시")

    page(at, "채팅")
    chat_agent_select(at, agent["id"])
    at.chat_input[0].set_value("37 * 41 은?").run()
    texts = " ".join(md.value for m in at.chat_message for md in m.markdown)
    check(not at.exception and "1517" in texts.replace(",", ""), "채팅 답변 표시")
    check(any("get_security_alarm_summary" in w.value for w in at.warning), "관리자: 부서A 도구 제외 경고 표시")

    page(at, "스케줄")
    check(any(PREFIX + "ui" in str(df.value.to_dict()) for df in at.dataframe), "스케줄 목록 표시")
    page(at, "에이전트")
    page(at, "표준 문서")
    page(at, "대시보드")
    check(len(at.metric) >= 8, f"대시보드 KPI 타일 {len(at.metric)}개")
    page(at, "관리자")
    check([t.label for t in at.tabs] == ["사용자", "개인별 권한", "도구 권한", "토큰 한도", "사용량", "감사 로그"], "관리자 탭 6개")

    login(at, "user_a2")
    menu = at.sidebar.radio[1].options
    check("관리자" not in menu and "대시보드" not in menu, "일반 사용자: 관리자·대시보드 메뉴 없음")
    page(at, "채팅")
    chat_agent_select(at, agent["id"])
    check(not any("get_security_alarm_summary" in w.value for w in at.warning), "같은 부서 사용자: 부서A 도구 경고 없음")

    login(at, "user_b")
    page(at, "채팅")
    chat_agent_select(at, agent["id"])
    check(any("부서A" in w.value for w in at.warning), "다른 부서 사용자: 부서A 도구 제외 경고 표시")
finally:
    cleanup(admin)
