r"""포털(React) 화면 E2E: 실제 브라우저로 로그인 → 에이전트 MCP 공개 요청·승인 → 플레이그라운드 → 연결·사용자·데이터 플랫폼(MOCK) 화면.

    .\.venv\Scripts\python.exe tests\web_e2e.py            (화면 없이)
    .\.venv\Scripts\python.exe tests\web_e2e.py --show     (브라우저 창을 띄워서)

준비: AUTH_MODE=mock 백엔드(:8000), MOCK 시스템(run_mock_systems.py), 포털 빌드(web 폴더에서 npm run build).
브라우저는 PC 에 설치된 Edge 를 쓴다 (따로 내려받지 않음). 대화형 플레이그라운드는 실제 GPT 를 1회 부른다.
빌드본(:8000/app/)을 대상으로 한다 — 응답 헤더(CSP)는 빌드본에만 붙기 때문이다.
"""
import re
import sys

import requests
from playwright.sync_api import Page, expect, sync_playwright

from _common import B, PREFIX, Client, check, cleanup, wait_backend

APP = f"{B}/app"
NAME = PREFIX + "포털 계산"
DP = requests.get(f"{B}/health", timeout=5).json().get("mock_data_platform_url") or "http://127.0.0.1:9203"
problems: list[str] = []


def login(page: Page, username: str) -> None:
    page.goto(f"{APP}/")
    switch = page.get_by_role("button", name="사용자 바꾸기")
    # 화면이 그려질 때까지 기다린다: 로그인 화면이거나, 이미 다른 사용자로 들어와 있거나
    expect(page.get_by_test_id("persona-admin").or_(switch)).to_be_visible()
    if switch.count():
        switch.click()
    page.get_by_test_id(f"persona-{username}").click()
    expect(page.get_by_role("button", name="사용자 바꾸기")).to_be_visible()


def pick_tool(page: Page, name: str) -> None:
    """에이전트 폼의 도구 선택: 이름으로 찾아 고른다 (목록이 길어 보이는 것만 그려지므로 검색해서 고른다)."""
    box = page.get_by_label("도구", exact=True)
    box.click()
    box.fill(name)
    page.locator(".ant-select-item-option", has_text=name).first.click()
    page.keyboard.press("Escape")


def menu(page: Page, label: str) -> None:
    # 메뉴 이름 앞에 아이콘 이름이 붙는다. '에이전트'가 '에이전트 채팅'·'멀티 에이전트'와 헷갈리지 않게 이름 전체를 맞춘다
    page.get_by_role("menuitem", name=re.compile(rf"^(\S+ )?{re.escape(label)}( \d+)?$")).click()


def row(page: Page, text: str):
    return page.locator("tr", has_text=text)


wait_backend()
check(requests.get(f"{B}/health").json().get("portal") is True, "백엔드가 포털 빌드를 제공 (/app)")
admin = Client("admin")
cleanup(admin)
requests.delete(f"{DP}/console/data/deals/ZZ-UI", timeout=5)
requests.delete(f"{DP}/console/tables/zz_ui_시험", timeout=5)

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless="--show" not in sys.argv)
    page = browser.new_page(viewport={"width": 1400, "height": 900})
    page.set_default_timeout(15000)
    # 콘솔 오류와 CSP 위반을 모은다 (개발 서버가 아니라 빌드본이라 실제 응답 헤더가 적용된다)
    page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: problems.append(str(e)))
    try:
        # ---------- 로그인 ----------
        page.goto(f"{APP}/")
        expect(page.get_by_text("테스트용 로그인입니다")).to_be_visible()
        check(page.get_by_test_id("persona-admin").count() == 1 and page.get_by_test_id("persona-user_d").count() == 1,
              "로그인 화면: 역할별 테스트 사용자 목록 (관리자 ~ MCP 꺼진 사용자)")
        check(page.locator("h4", has_text="관리자").count() == 1 and page.locator("h4", has_text="제작자").count() == 1,
              "로그인 화면: 역할별로 묶어 보여 줌")
        login(page, "user_a")
        check(page.get_by_role("menuitem", name="MCP 공개 승인").count() == 0
              and page.get_by_role("menuitem", name="데이터 플랫폼 (MOCK)").count() == 0, "제작자: 관리자 메뉴가 보이지 않음")
        page.goto(f"{APP}/agents")
        expect(page.get_by_role("heading", name="에이전트", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="사용자 바꾸기")).to_be_visible()
        check(True, "새로고침·주소로 바로 열기: 로그인 유지")
        cookies = page.context.cookies()
        session = next((c for c in cookies if c["name"] == "ap_session"), None)
        check(session is not None and session["httpOnly"] and session["sameSite"] == "Strict",
              "세션 쿠키: HttpOnly + SameSite=Strict")
        check(page.evaluate("document.cookie").find("ap_session") < 0 and page.evaluate("Object.keys(localStorage).length") == 0,
              "화면 코드에서 세션 쿠키가 보이지 않고 브라우저 저장소가 비어 있음")
        page.goto(f"{APP}/users")
        expect(page.get_by_text("이 화면을 볼 권한이 없습니다")).to_be_visible()
        check(True, "제작자가 관리자 화면 주소를 직접 열면 차단")

        # ---------- 에이전트 만들기 → MCP 공개 요청 ----------
        page.goto(f"{APP}/agents")
        page.get_by_role("button", name="에이전트 만들기").click()
        page.get_by_label("이름").fill(NAME)
        page.get_by_label("설명").fill("숫자 계산 전문 (포털 테스트)")
        page.get_by_label("지시문").fill("계산은 반드시 calculator 도구로 한다. 짧게 답한다.")
        pick_tool(page, "calculator")
        page.get_by_role("button", name="저장").click()
        expect(row(page, NAME)).to_be_visible()
        check(row(page, NAME).get_by_text("공개 안 함").count() == 1, "에이전트 만들기: 새 에이전트는 MCP 공개 안 함")
        agent_id = next(a["id"] for a in Client("user_a").get("/agents").json() if a["name"] == NAME)

        # 승인 전: 플레이그라운드에서는 내 에이전트가 보인다 (직접 호출)
        menu(page, "플레이그라운드")
        page.get_by_role("tab", name="직접 호출").click()
        page.get_by_test_id("tool-select").click()
        page.locator(".ant-select-item-option", has_text="list_agents").click()
        page.get_by_test_id("call-button").click()
        result = page.get_by_test_id("call-result")
        expect(result.get_by_text("성공")).to_be_visible(timeout=30000)
        text = result.inner_text()
        check(NAME in text and "MCP 공개 전" in text, "플레이그라운드 직접 호출: 승인 전인 내 에이전트가 '공개 전' 표시와 함께 보임")
        check("[데모] 사내 규정 안내" in text, "플레이그라운드 직접 호출: MCP 공개된 에이전트가 보임")

        menu(page, "에이전트")
        row(page, NAME).get_by_role("button", name="MCP 공개 요청").click()
        expect(row(page, NAME).get_by_text("승인 대기")).to_be_visible()
        check(True, "MCP 공개 요청 → 승인 대기")

        # ---------- 다른 부서 사용자: 승인 전에는 MCP 에서 보이지 않는다 (API 로 확인) ----------
        Client("user_a").patch(f"/agents/{agent_id}", json={"visibility": "public"})
        s = requests.Session()
        s.post(f"{B}/auth/login", json={"username": "user_b"}, headers={"Origin": B})
        listed = s.post(f"{B}/playground/call", json={"tool": "list_agents", "arguments": {}}, headers={"Origin": B}).json()["text"]
        check(NAME not in listed, "승인 전: 다른 사용자의 MCP 목록에는 나오지 않음 (전체 공개여도)")

        # ---------- 관리자 승인 ----------
        login(page, "admin")
        menu(page, "MCP 공개 승인")
        expect(row(page, NAME)).to_be_visible()
        check(row(page, "[데모] 관리자 운영 도우미").get_by_role("button", name="승인").is_disabled(),
              "승인 화면: 자기가 요청한 건은 승인 버튼이 꺼져 있음")
        row(page, NAME).get_by_role("button", name="승인").click()
        expect(row(page, NAME)).to_have_count(0)
        menu(page, "에이전트")
        expect(row(page, NAME).get_by_text("MCP 공개", exact=True)).to_be_visible()
        check(True, "관리자 승인 → MCP 공개")
        listed = s.post(f"{B}/playground/call", json={"tool": "list_agents", "arguments": {}}, headers={"Origin": B}).json()["text"]
        check(NAME in listed, "승인 후: 다른 사용자의 MCP 목록에 나옴")

        # ---------- 승인 뒤 도구를 바꾸면 다시 승인 대기 ----------
        row(page, NAME).get_by_role("button", name="고치기").click()
        expect(page.get_by_text("MCP 로 공개된 에이전트입니다")).to_be_visible()
        pick_tool(page, "get_current_time")
        page.get_by_role("button", name="저장").click()
        expect(row(page, NAME).get_by_text("승인 대기")).to_be_visible()
        check(True, "승인 뒤 도구를 바꾸면 다시 승인 대기로 돌아감")
        Client("admin2").post(f"/agents/{agent_id}/mcp/approve", json={})  # 관리자가 고쳤으므로 다른 관리자가 승인

        # ---------- 사용자 (MCP 허용) ----------
        menu(page, "사용자 (MCP 허용)")
        switch = page.get_by_test_id("mcp-switch-user_d")
        check(switch.get_attribute("aria-checked") == "false", "사용자 화면: MCP 가 꺼진 사용자가 꺼짐으로 보임")

        # ---------- 데이터 플랫폼 (MOCK): 범용 테이블 ----------
        menu(page, "데이터 플랫폼 (MOCK)")
        expect(page.get_by_test_id("table-voc_tickets")).to_be_visible()
        page.get_by_test_id("csv-upload").click()
        dialog = page.get_by_role("dialog")
        dialog.locator("input[type=file]").set_input_files(
            {"name": "zz ui 시험.csv", "mimeType": "text/csv", "buffer": "지역,건수,담당 부서\n서울,3,부서A\n부산,5,부서B\n".encode("cp949")})
        expect(dialog.get_by_label("테이블 이름")).to_have_value("zz_ui_시험")
        dialog.get_by_role("button", name="올리기").click()
        expect(page.get_by_text("컬럼 이름으로 바꾼 머리글")).to_be_visible()
        page.get_by_role("button", name="OK").or_(page.get_by_role("button", name="확인")).or_(page.get_by_role("button", name="알겠습니다")).first.click()
        expect(page.locator("tr", has_text="부산")).to_be_visible()
        uploaded = next(t for t in requests.get(f"{DP}/console/tables").json()["tables"] if t["name"] == "zz_ui_시험")
        check(uploaded["row_count"] == 2 and [c["type"] for c in uploaded["columns"]] == ["text", "number", "text"],
              "데이터 플랫폼: CSV(CP949 한글)로 새 테이블 만들기 (형식 추정)")
        page.get_by_role("tab", name="컬럼·권한").click()
        rule = page.locator(".ant-form-item", has_text="② 어떤 행을 보나")
        rule.locator(".ant-select").first.click()
        page.locator(".ant-select-item-option", has_text="기준 컬럼이 내 부서인 행만").click()
        rule.locator(".ant-select").nth(1).click()
        page.locator(".ant-select-item-option", has_text="담당_부서").last.click()
        page.get_by_test_id("policy-save").click()
        expect(page.get_by_text("다음 조회부터 바로 적용됩니다")).to_be_visible()  # 앞 단계의 다른 "저장했습니다" 알림과 구분
        page.get_by_role("tab", name="조회 시험").click()
        page.get_by_test_id("query-user").click()
        page.locator(".ant-select-item-option", has_text="user_b").click()
        page.get_by_test_id("query-run").click()
        result = page.get_by_test_id("query-result")
        expect(result.get_by_text("허용 (권한에 따라 걸러짐)")).to_be_visible()
        check("부산" in result.inner_text() and "서울" not in result.inner_text(), "데이터 플랫폼: 행 필터를 저장하면 조회 시험에 바로 적용 (user_b 는 부서B 행만)")
        page.get_by_label("SQL").fill("DELETE FROM zz_ui_시험")
        page.get_by_test_id("query-run").click()
        expect(result.get_by_text("거부 (403)")).to_be_visible()
        check(True, "데이터 플랫폼: 읽기 전용 (DELETE 거부)")
        page.get_by_role("button", name="테이블 삭제").click()
        page.get_by_role("button", name="확 인").or_(page.get_by_role("button", name="확인")).or_(page.get_by_role("button", name="OK")).first.click()
        expect(page.get_by_test_id("table-zz_ui_시험")).to_have_count(0)

        # ---------- 데이터 플랫폼 (MOCK): 고정 서비스 데이터 (인사·영업·고객) ----------
        page.get_by_role("tab", name="고정 서비스 데이터").click()
        page.get_by_role("tab", name="영업").click()
        page.get_by_role("button", name="행 추가").click()
        dialog = page.get_by_role("dialog")
        values = {"deal_id": "ZZ-UI", "quarter": "2026-Q4", "department": "부서A", "owner": "E1001", "customer": "포털시험",
                  "stage": "제안", "amount": "4321"}
        for key, value in values.items():
            dialog.get_by_label(key, exact=False).first.fill(value)
        dialog.get_by_role("button", name="저장").click()
        expect(row(page, "ZZ-UI")).to_be_visible()
        check(any(d["deal_id"] == "ZZ-UI" and d["amount"] == 4321 for d in requests.get(f"{DP}/console/data").json()["datasets"]["deals"]["rows"]),
              "MOCK 데이터: 행 추가가 데이터 플랫폼에 반영됨 (숫자 항목은 숫자로)")
        row(page, "ZZ-UI").get_by_role("button", name="고치기").click()
        page.get_by_role("dialog").get_by_label("stage").fill("계약")
        page.get_by_role("dialog").get_by_role("button", name="저장").click()
        expect(row(page, "ZZ-UI").get_by_text("계약")).to_be_visible()
        row(page, "ZZ-UI").get_by_role("button", name="삭제").click()
        page.get_by_role("button", name="확 인").or_(page.get_by_role("button", name="확인")).first.click()
        expect(row(page, "ZZ-UI")).to_have_count(0)
        check(True, "MOCK 데이터: 고치기 · 삭제")

        # ---------- MCP 연결 ----------
        menu(page, "MCP 연결")
        expect(page.get_by_text("테스트용 로그인에서는 실제 AI 클라이언트")).to_be_visible()
        check(page.get_by_text("/mcp").first.is_visible(), "MCP 연결 화면: MCP 주소와 안내")

        # ---------- MCP 가 꺼진 사용자 ----------
        login(page, "user_d")
        menu(page, "플레이그라운드")
        expect(page.get_by_text("내 MCP 사용이 꺼져 있습니다")).to_be_visible()
        page.get_by_role("tab", name="직접 호출").click()
        expect(page.get_by_text("MCP 도구 목록을 불러오지 못했습니다")).to_be_visible()
        check(page.get_by_text("MCP 사용이 허용되지 않은 사용자입니다").first.is_visible(), "MCP 가 꺼진 사용자: 플레이그라운드 호출 거부")
        problems.clear()  # 위 403 은 의도한 거부라 콘솔 오류에서 뺀다

        # ---------- 대화형 플레이그라운드 (실제 GPT) ----------
        login(page, "user_a")
        menu(page, "플레이그라운드")
        expect(page.get_by_test_id("chat-examples")).to_be_visible()
        check(page.get_by_test_id("chat-example").count() >= 10 and "user_a 부서A 팀장 (지금)" in page.get_by_test_id("chat-examples").inner_text(),
              "대화형: 예시 질문 목록이 보이고 지금 사용자의 예상 결과가 표시됨")
        page.get_by_test_id("chat-example").first.click()
        check(page.get_by_test_id("chat-input").input_value() == "쓸 수 있는 에이전트가 뭐가 있는지 알려줘", "대화형: 예시 질문을 누르면 입력칸에 들어감")
        page.get_by_test_id("chat-input").fill(f"'{NAME}' 에이전트에게 17 곱하기 23 을 계산해 달라고 해줘")
        page.get_by_role("button", name="보내기").click()
        expect(page.get_by_test_id("chat-answer")).to_be_visible(timeout=180000)
        turn = page.get_by_test_id("chat-turn").inner_text()
        check(page.get_by_test_id("step-tool-call").count() >= 1 and "ask_agent" in turn, "대화형: AI 가 고른 도구(ask_agent)가 단계로 보임")
        check("391" in page.get_by_test_id("chat-answer").inner_text(), "대화형: 에이전트 결과로 답함 (17×23=391)")
        check("모델이 밝힌 이유" in turn or "추론 요약" in turn, "대화형: 도구를 고른 이유가 보임")
        check("에이전트가 안에서 한 일" in turn, "대화형: 에이전트가 안에서 한 일(실행 기록)이 보임")

        serious = [m for m in problems if "favicon" not in m]
        check(not serious, f"콘솔 오류·CSP 위반 없음 {serious[:3] if serious else ''}")
    finally:
        requests.delete(f"{DP}/console/data/deals/ZZ-UI", timeout=5)
        requests.delete(f"{DP}/console/tables/zz_ui_시험", timeout=5)
        cleanup(admin)
        browser.close()
print("\n포털 화면 E2E 통과")
