r"""Streamlit 화면 스모크 테스트 (브라우저 없이 실행). AUTH_MODE=mock 백엔드를 띄운 상태에서 실행한다.

    .\.venv\Scripts\python.exe tests\ui_smoke.py
"""
from _common import PREFIX, ROOT, Client, check, cleanup, wait_backend
from streamlit.testing.v1 import AppTest

APP = str(ROOT / "frontend" / "app.py")

wait_backend()
admin = Client("admin")
cleanup(admin)
# 부서 제한 경고 시험: 시각 도구를 시험 동안만 부서A 전용으로 (finally 에서 원복)
DEPT_TOOL = "get_current_time"
admin.patch(f"/tool-policies/{DEPT_TOOL}", json={"allowed_departments": ["부서A"]})
agent = admin.post("/agents", json={"name": PREFIX + "ui", "visibility": "public",
                                    "tools": ["calculator", DEPT_TOOL]}).json()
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
    check(menu[0] == "멀티 에이전트" and {"스케줄", "웹훅", "대시보드", "커넥터", "관리자"} <= set(menu), f"관리자 메뉴: {menu}")

    # 멀티 에이전트 (첫 화면)
    check(not at.exception and at.header[0].value == "🤝 멀티 에이전트", "첫 화면: 멀티 에이전트")
    at.chat_input[0].set_value("23 곱하기 19 는 얼마야?").run()
    check(not at.exception and any("협업 과정" in e.label for e in at.expander), "멀티 에이전트: 협업 과정 표시")
    texts = " ".join(md.value for m in at.chat_message for md in m.markdown)
    check("437" in texts, "멀티 에이전트: 답변 표시")

    page(at, "에이전트 채팅")
    chat_agent_select(at, agent["id"])
    at.chat_input[0].set_value("37 * 41 은?").run()
    texts = " ".join(md.value for m in at.chat_message for md in m.markdown)
    check(not at.exception and "1517" in texts.replace(",", ""), "채팅 답변 표시 (스트리밍)")
    check(any(b.label == "👍" for b in at.button) and any(b.label == "👎" for b in at.button), "답변 아래 피드백 버튼")
    check(any(DEPT_TOOL in w.value for w in at.warning), "관리자: 부서A 전용 도구 제외 경고 표시")

    page(at, "스케줄")
    check(any(PREFIX + "ui" in str(df.value.to_dict()) for df in at.dataframe), "스케줄 목록 표시")
    page(at, "웹훅")
    check(at.header[0].value == "🪝 웹훅", "웹훅 화면 (관리자·제작자)")
    page(at, "에이전트")
    page(at, "문서")
    check(at.header[0].value == "📚 문서 (데이터 플랫폼)", "문서 화면 (데이터 플랫폼 안내)")
    page(at, "데이터 플랫폼 (MOCK)")
    check(at.header[0].value == "🧪 데이터 플랫폼 (MOCK)"
          and [t.label for t in at.tabs] == ["조회 시험", "사용자 비교", "문서", "권한(IAM) 편집", "판단 기록", "원본 데이터"],
          "데이터 플랫폼 (MOCK) 시험 화면: 탭 6개")
    page(at, "대시보드")
    check(len(at.metric) >= 11, f"대시보드 KPI 타일 {len(at.metric)}개 (답변 품질 포함)")
    page(at, "커넥터")
    check(at.header[0].value == "🔌 커넥터" and any("허용 주소" in e.label for e in at.expander), "커넥터 화면 (관리자: 허용 주소·승인)")
    page(at, "관리자")
    check([t.label for t in at.tabs] == ["사용자", "개인별 권한", "도구 권한", "토큰 한도", "사용량", "감사 로그"], "관리자 탭 6개")

    login(at, "user_a")
    check("커넥터" in at.sidebar.radio[1].options and "관리자" not in at.sidebar.radio[1].options, "제작자: 커넥터 메뉴(등록 요청)")
    page(at, "커넥터")
    check(not any("허용 주소" in e.label for e in at.expander), "제작자: 허용 주소 편집 없음")

    login(at, "user_a2")
    menu = at.sidebar.radio[1].options
    check(not {"관리자", "대시보드", "커넥터", "웹훅"} & set(menu), "일반 사용자: 관리자·대시보드·커넥터·웹훅 메뉴 없음")
    page(at, "에이전트 채팅")
    chat_agent_select(at, agent["id"])
    check(not any(DEPT_TOOL in w.value for w in at.warning), "같은 부서 사용자: 부서A 전용 도구 경고 없음")

    login(at, "user_b")
    page(at, "에이전트 채팅")
    chat_agent_select(at, agent["id"])
    check(any("부서A" in w.value for w in at.warning), "다른 부서 사용자: 부서A 도구 제외 경고 표시")
finally:
    admin.patch(f"/tool-policies/{DEPT_TOOL}", json={"allowed_departments": []})
    cleanup(admin)
