r"""포털(React) 운영 화면 E2E: 에이전트 채팅(스트리밍·실행 전 승인·피드백·실행 추적·파일) → 멀티 에이전트 → 스케줄 → 웹훅 →
커넥터(등록 요청·승인) → 대시보드 → 관리자(사용자·개인별 권한·도구 권한·토큰 한도·사용량·감사 로그) → 역할별 메뉴.

    .\.venv\Scripts\python.exe tests\web_e2e_screens.py            (화면 없이)
    .\.venv\Scripts\python.exe tests\web_e2e_screens.py --show     (브라우저 창을 띄워서)

준비: AUTH_MODE=mock 백엔드, MOCK 시스템, 데모 커넥터(setup_demo.py), 포털 빌드(build_web.ps1). 실제 GPT 를 10회 안팎 부른다.
다른 주소의 백엔드를 시험하려면 BACKEND_URL 을, 화면 사진을 남기려면 SHOTS(폴더)를 환경변수로 준다.
로그인·MCP 공개·플레이그라운드·데이터 플랫폼 화면은 web_e2e.py 가 맡는다.
"""
import os
import re
import sys
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

from _common import B, PREFIX, Client, cleanup, wait_backend

APP = f"{B}/app"
AGENT = PREFIX + "화면 계산"
NAME = PREFIX + "화면"
CONNECTOR = PREFIX + "ui"
NEW_USER = PREFIX + "ui_user"
SHOTS = os.getenv("SHOTS")
LONG = 240_000  # GPT 를 부르는 단계를 기다리는 시간(ms)
problems: list[str] = []
failed: list[str] = []


def check(cond, msg):
    """실패해도 끝까지 간다 (화면 여러 개를 한 번에 보려고). 마지막에 실패가 있으면 종료 코드 1."""
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failed.append(msg)


def shot(page: Page, name: str) -> None:
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(SHOTS) / f"{name}.png"), full_page=True)


def login(page: Page, username: str) -> None:
    page.goto(f"{APP}/")
    switch = page.get_by_role("button", name="사용자 바꾸기")
    expect(page.get_by_test_id("persona-admin").or_(switch)).to_be_visible()
    if switch.count():
        switch.click()
    page.get_by_test_id(f"persona-{username}").click()
    expect(page.get_by_role("button", name="사용자 바꾸기")).to_be_visible()


def menu_item(page: Page, label: str):
    # 메뉴 이름 앞에 아이콘 이름이 붙는다 (예: "comment 에이전트 채팅"). 끝이 같은 다른 메뉴와 헷갈리지 않게 이름 전체를 맞춘다
    return page.get_by_role("menuitem", name=re.compile(rf"^(\S+ )?{re.escape(label)}$"))


def menu(page: Page, label: str) -> None:
    menu_item(page, label).click()


def has_menu(page: Page, label: str) -> bool:
    return menu_item(page, label).count() == 1


def row(page: Page, text: str):
    return page.locator("tr", has_text=text)


def pick(page: Page, box, text: str) -> None:
    """antd 선택 상자에서 글자로 찾아 고른다."""
    box.click()
    page.keyboard.type(text)
    page.locator(".ant-select-dropdown:visible .ant-select-item-option", has_text=text).first.click()


def send(page: Page, text: str) -> None:
    page.get_by_test_id("composer").fill(text)
    page.get_by_test_id("send").click()


def step(title: str, fn) -> None:
    """화면 하나의 시험. 중간에 멈춰도(시간 초과 등) 다음 화면으로 넘어간다."""
    only = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--only=")), "")
    if only and only not in title:
        return
    print(f"--- {title}")
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(False, f"{title}: {type(e).__name__}: {' | '.join(str(e).splitlines()[:8])[:900]}")
        shot(page, f"fail_{title}")
        page.goto(f"{APP}/")  # 열려 있던 창(서랍·모달)이 다음 화면 시험을 막지 않게 한다


wait_backend()
admin = Client("admin")
cleanup(admin)
admin.patch("/tool-policies/calculator", json={"requires_approval": False})
agent = admin.post("/agents", json={"name": AGENT, "description": "숫자 계산을 계산기 도구로 한다", "visibility": "public",
                                    "system_prompt": "계산은 반드시 calculator 도구로 한다.", "tools": ["calculator"]}).json()

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless="--show" not in sys.argv)
    page = browser.new_page(viewport={"width": 1400, "height": 900})
    page.set_default_timeout(15000)
    # 콘솔 오류와 실패한 요청을 모은다. '자원을 불러오지 못함' 콘솔 문구에는 주소가 없으므로 응답에서 주소와 함께 따로 모은다
    page.on("console", lambda m: problems.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    page.on("pageerror", lambda e: problems.append(str(e)))
    expected = lambda r: (r.status == 401 and r.url.endswith("/me")) or "favicon" in r.url  # 로그인 전 /me 는 401 이 정상  # noqa: E731
    page.on("response", lambda r: problems.append(f"{r.status} {r.request.method} {r.url}") if r.status >= 400 and not expected(r) else None)

    def chat_screen():
        login(page, "admin")
        check(all(has_menu(page, m) for m in ("에이전트 채팅", "멀티 에이전트", "스케줄", "웹훅", "커넥터", "대시보드", "관리자")),
              "관리자: 새 메뉴 7개가 보임")
        page.goto(f"{APP}/chat?agent={agent['id']}")
        expect(page.get_by_role("heading", name=AGENT)).to_be_visible()
        check("AI 답변은 초안입니다" in page.inner_text("body"), "채팅: 'AI 답변은 초안' 안내")
        send(page, "37 곱하기 41 은 얼마야?")
        expect(page.get_by_test_id("stop")).to_be_visible()
        check(True, "채팅: 실행 중에는 '중단' 버튼")
        expect(page.locator("[data-testid^=up-]").first).to_be_visible(timeout=LONG)
        answer = page.get_by_test_id("bubble-assistant").last.inner_text().replace(",", "")
        check("1517" in answer, "채팅: 답변 표시 (37×41=1517)")
        check("도구 호출" in page.inner_text("body") and "calculator" in page.inner_text("body"), "채팅: 도구 호출 내역 표시")
        check(re.search(r"[?&]c=\d+", page.url) is not None, "채팅: 새 대화가 주소에 남음 (새로고침해도 유지)")
        page.locator("[data-testid^=up-]").first.click()
        expect(page.get_by_text("의견 감사합니다")).to_be_visible()
        check(True, "채팅: 👍 피드백 저장")
        page.locator("[data-testid^=trace-]").first.click()
        expect(page.get_by_text("모델 호출").first).to_be_visible()
        check("도구 실행" in page.inner_text("body"), "채팅: 실행 추적(모델 호출·도구 실행) 표시")
        shot(page, "chat")
        page.reload()
        expect(page.get_by_test_id("bubble-assistant").last).to_contain_text("1")
        check("37 곱하기 41" in page.inner_text("body"), "채팅: 새로고침 뒤에도 같은 대화가 열림")

    def approval_screen():
        admin.patch("/tool-policies/calculator", json={"requires_approval": True})
        page.goto(f"{APP}/chat?agent={agent['id']}")
        expect(page.get_by_role("heading", name=AGENT)).to_be_visible()
        send(page, "123 곱하기 456 을 계산해줘")
        expect(page.get_by_test_id("approvals")).to_be_visible(timeout=LONG)
        check("calculator" in page.get_by_test_id("approvals").inner_text(), "실행 전 승인: 승인 상자에 도구와 넘길 값 표시")
        check(page.get_by_test_id("composer").is_disabled(), "실행 전 승인: 결정 전에는 새 메시지 불가")
        shot(page, "approval")
        page.locator("[data-testid^=approve-]").first.click()
        expect(page.get_by_test_id("approvals")).to_have_count(0, timeout=LONG)
        expect(page.locator("[data-testid^=up-]").first).to_be_visible(timeout=LONG)
        check("56088" in page.get_by_test_id("bubble-assistant").last.inner_text().replace(",", ""), "실행 전 승인: 승인하면 실행 후 이어서 답함 (56088)")
        admin.patch("/tool-policies/calculator", json={"requires_approval": False})
        send(page, "방금 계산 결과를 엑셀 파일로 만들어줘")
        expect(page.locator("[data-testid^=file-]").first).to_be_visible(timeout=LONG)
        with page.expect_download() as d:
            page.locator("[data-testid^=file-]").first.click()
        check(d.value.suggested_filename.endswith(".xlsx"), f"파일: 엑셀 내려받기 ({d.value.suggested_filename})")

    def multi_screen():
        menu(page, "멀티 에이전트")
        expect(page.get_by_role("heading", name="멀티 에이전트")).to_be_visible()  # 화면이 바뀐 뒤에 입력한다
        send(page, f"23 곱하기 19 는 얼마야? '{AGENT}' 에이전트에게 맡겨서 계산해줘")
        expect(page.locator("[data-testid^=up-]").first).to_be_visible(timeout=LONG)
        body = page.inner_text("body")
        check("437" in page.get_by_test_id("bubble-assistant").last.inner_text().replace(",", ""), "멀티 에이전트: 종합 답변 (437)")
        check("협업 과정" in body, "멀티 에이전트: 협업 과정 표시")
        check(re.search(r"[?&]o=\d+", page.url) is not None, "멀티 에이전트: 작업이 주소에 남음")
        check(page.locator("text=23 곱하기 19").count() >= 2, "멀티 에이전트: 왼쪽 작업 목록에 추가됨")
        shot(page, "multi")

    def schedule_screen():
        menu(page, "스케줄")
        page.get_by_test_id("new-schedule").click()
        page.get_by_label("이름").fill(NAME)
        page.get_by_label("요청 내용").fill("12 더하기 30 은 얼마야?")
        pick(page, page.get_by_label("실행 대상"), AGENT)
        page.get_by_role("button", name="만들기", exact=True).click()
        expect(row(page, NAME)).to_be_visible()
        check("매일" in row(page, NAME).inner_text(), "스케줄: 만들기 → 목록에 표시 (매일 09:00)")
        row(page, NAME).locator("[data-testid^=schedule-run-]").click()
        expect(page.get_by_text(f"실행 이력: {NAME}")).to_be_visible(timeout=LONG)
        drawer = page.locator(".ant-drawer-section")
        expect(drawer.locator("tr", has_text="지금 실행").first).to_be_visible()
        check("success" in drawer.inner_text(), "스케줄: 지금 실행 → 실행 이력에 success")
        shot(page, "schedule")
        page.locator(".ant-drawer-close").click()
        row(page, NAME).locator("[data-testid^=schedule-switch-]").click()
        expect(page.get_by_text("중지했습니다")).to_be_visible()
        check(True, "스케줄: 사용/중지 전환")

    def webhook_screen():
        menu(page, "웹훅")
        page.get_by_test_id("new-webhook").click()
        page.get_by_label("이름").fill(NAME)
        pick(page, page.get_by_label("실행 대상"), AGENT)
        page.get_by_label("요청 내용").fill("이벤트의 a 와 b 를 더한 값을 알려줘.\n{payload}")
        page.get_by_role("button", name="만들기", exact=True).click()
        expect(page.get_by_test_id("webhook-token")).to_be_visible()
        check(page.get_by_test_id("webhook-token").inner_text().strip().startswith("wh_"), "웹훅: 만들면 토큰을 한 번 보여 줌")
        shot(page, "webhook_token")
        page.get_by_role("button", name="토큰을 옮겨 적었습니다").click()
        expect(row(page, NAME)).to_be_visible()
        row(page, NAME).locator("[data-testid^=webhook-test-]").click()
        page.locator(".ant-modal textarea").fill('{"a": 40, "b": 2}')
        page.get_by_role("button", name="실행", exact=True).click()
        expect(page.get_by_test_id("webhook-test-result")).to_be_visible(timeout=LONG)
        result = page.get_by_test_id("webhook-test-result").inner_text()
        check("success" in result and "42" in result, "웹훅: 시험 실행 → 결과 표시 (40+2=42)")
        page.locator(".ant-modal-footer").get_by_role("button", name="닫기").click()
        row(page, NAME).get_by_role("button", name="수신 이력").click()
        expect(page.locator(".ant-drawer-section tr", has_text="시험").first).to_be_visible()
        check(True, "웹훅: 수신 이력에 시험 실행이 남음")
        page.locator(".ant-drawer-close").click()

    def connector_screen():
        menu(page, "커넥터")
        expect(row(page, "access")).to_be_visible()
        check(page.get_by_test_id("connector-approval-access").inner_text() == "승인됨" and "127.0.0.1" in page.inner_text("body"),
              "커넥터: 목록(승인 상태)과 허용 주소 표시")
        page.get_by_test_id("connector-open-access").click()
        expect(page.get_by_text("access__list_sites")).to_be_visible()
        check(True, "커넥터: 자세히 → 가져온 도구 목록")
        shot(page, "connector")
        # 제작자가 등록을 요청하고, 요청자가 아닌 관리자가 승인한다
        login(page, "user_a")
        menu(page, "커넥터")
        page.get_by_test_id("new-connector").click()
        pick(page, page.get_by_label("유형"), "MCP 서버")
        page.get_by_label("이름 (도구 이름 앞에 붙습니다)").fill(CONNECTOR)
        page.get_by_label("표시 이름").fill(NAME)
        page.get_by_label("MCP 서버 주소 (Streamable HTTP)").fill("http://127.0.0.1:9201/mcp")
        page.get_by_role("button", name="등록 요청", exact=True).click()
        expect(page.get_by_test_id(f"connector-approval-{CONNECTOR}")).to_have_text("승인 대기")
        check(page.locator("text=허용 주소 목록").count() == 1 and page.get_by_role("button", name="저장").count() == 0,
              "커넥터: 제작자는 등록 요청만 (허용 주소는 보기만)")
        login(page, "admin")
        menu(page, "커넥터")
        page.get_by_test_id(f"connector-open-{CONNECTOR}").click()
        page.get_by_test_id("connector-approve").click()
        expect(page.get_by_test_id(f"connector-approval-{CONNECTOR}")).to_have_text("승인됨")
        check(f"{CONNECTOR}__" in page.locator(".ant-drawer-section").inner_text(), "커넥터: 다른 관리자가 승인 → 도구로 등록")
        page.locator(".ant-drawer-close").click()

    def dashboard_screen():
        menu(page, "대시보드")
        expect(page.get_by_test_id("kpis")).to_be_visible()
        check(page.locator("svg[role=img]").count() == 2, "대시보드: 일별 추이 차트 2개")
        body = page.inner_text("body")
        check(all(t in body for t in ("오늘 채팅", "오늘 토큰", "부서별 토큰", "권한 거부 유형", "답변 품질", "최근 오류")), "대시보드: 지표·분포·답변 품질·오류")
        check(AGENT in body, "대시보드: 방금 쓴 에이전트가 집계에 나옴")
        chart = page.locator("svg[role=img]").first
        chart.scroll_into_view_if_needed()
        box = chart.bounding_box()
        page.mouse.move(box["x"] + box["width"] - 30, box["y"] + box["height"] / 2)
        expect(page.get_by_text(re.compile(r"\d{4}-\d{2}-\d{2} [\d,]+ 토큰"))).to_be_visible()
        check(True, "대시보드: 차트에 마우스를 올리면 그날 값 표시")
        shot(page, "dashboard")

    def admin_screen():
        menu(page, "관리자")
        page.get_by_test_id("new-user").click()
        page.get_by_label("아이디").fill(NEW_USER)
        page.get_by_label("이름").fill("화면 시험")
        page.get_by_label("부서").fill("부서B")
        page.get_by_role("button", name="저장", exact=True).click()
        expect(page.get_by_test_id("api-key")).to_be_visible()
        check(len(page.get_by_test_id("api-key").inner_text().strip()) > 20, "관리자·사용자: 추가하면 API 키를 한 번 보여 줌")
        page.get_by_role("button", name="키를 옮겨 적었습니다").click()
        expect(row(page, NEW_USER)).to_be_visible()
        shot(page, "admin_users")

        page.get_by_role("tab", name="개인별 권한").click()
        pick(page, page.get_by_test_id("permission-user"), NEW_USER)
        expect(row(page, "calculator")).to_be_visible()
        check("사용 가능" in row(page, "calculator").inner_text(), "관리자·개인별 권한: 사용자를 고르면 도구별 결과 표시")
        row(page, "calculator").get_by_test_id("override-calculator").click()
        page.locator(".ant-select-dropdown:visible .ant-select-item-option", has_text="차단").click()
        expect(row(page, "calculator")).to_contain_text("사용 불가")
        check(True, "관리자·개인별 권한: 개인 차단 → 바로 '사용 불가'")
        check("볼 수 있는 에이전트" in page.inner_text("body"), "관리자·개인별 권한: 볼 수 있는 에이전트 목록")
        shot(page, "admin_permissions")

        page.get_by_role("tab", name="도구 권한").click()
        page.get_by_test_id("edit-tool-get_current_time").click()
        pick(page, page.get_by_label("허용 부서 (비우면 모든 부서)"), "부서A")
        page.keyboard.press("Escape")
        page.get_by_role("button", name="저장", exact=True).click()
        expect(row(page, "get_current_time")).to_contain_text("부서A")
        check(True, "관리자·도구 권한: 허용 부서를 바꾸면 목록에 반영")
        admin.patch("/tool-policies/get_current_time", json={"allowed_departments": None})

        page.get_by_role("tab", name="토큰 한도").click()
        expect(page.get_by_test_id("default-limit")).to_be_visible()
        expect(row(page, "admin").first).to_be_visible()
        check("오늘 사용 현황" in page.inner_text("body") and row(page, "admin").count() >= 1, "관리자·토큰 한도: 기본 한도와 오늘 사용 현황")
        page.get_by_role("tab", name="사용량").click()
        expect(row(page, "admin").first).to_be_visible()
        page.get_by_role("tab", name="감사 로그").click()
        expect(row(page, "tool_override.update").first).to_be_visible()
        check(True, "관리자·감사 로그: 방금 한 권한 변경이 기록에 보임")
        pick(page, page.get_by_test_id("audit-action"), "user.create")
        expect(row(page, "user.create").first).to_be_visible()
        check(page.locator("tbody tr", has_text="tool_override.update").count() == 0, "관리자·감사 로그: 동작으로 거르기")
        shot(page, "admin_audit")

    def roles_screen():
        login(page, "security")
        check(all(has_menu(page, m) for m in ("웹훅", "커넥터", "대시보드", "관리자")), "보안 담당자: 관리 메뉴가 보임")
        menu(page, "관리자")
        expect(page.get_by_text("조회 전용")).to_be_visible()
        expect(row(page, "admin").first).to_be_visible()
        check(page.get_by_test_id("new-user").count() == 0 and page.get_by_role("button", name="고치기").count() == 0,
              "보안 담당자: 관리자 화면은 조회 전용 (추가·고치기 버튼 없음)")
        menu(page, "웹훅")
        expect(row(page, NAME)).to_be_visible()
        check(page.get_by_test_id("new-webhook").count() == 0 and row(page, NAME).get_by_role("button", name="삭제").count() == 0,
              "보안 담당자: 남의 웹훅을 보기만 함")
        menu(page, "커넥터")
        expect(row(page, "access")).to_be_visible()
        check(page.get_by_test_id("new-connector").count() == 0, "보안 담당자: 커넥터 등록 요청 버튼 없음")
        menu(page, "대시보드")
        expect(page.get_by_test_id("kpis")).to_be_visible()
        check(True, "보안 담당자: 대시보드 조회")

        login(page, "user_a2")
        check(not any(has_menu(page, m) for m in ("웹훅", "커넥터", "대시보드", "관리자")) and has_menu(page, "에이전트 채팅") and has_menu(page, "스케줄"),
              "일반 사용자: 채팅·멀티 에이전트·스케줄만 보이고 웹훅·커넥터·대시보드·관리자는 없음")
        page.goto(f"{APP}/admin")
        expect(page.get_by_text("이 화면을 볼 권한이 없습니다")).to_be_visible()
        check(True, "일반 사용자: 주소로 직접 가도 관리자 화면은 막힘")

    try:
        step("에이전트 채팅", chat_screen)
        step("실행 전 승인 · 파일", approval_screen)
        step("멀티 에이전트", multi_screen)
        step("스케줄", schedule_screen)
        step("웹훅", webhook_screen)
        step("커넥터", connector_screen)
        step("대시보드", dashboard_screen)
        step("관리자", admin_screen)
        step("역할별 화면", roles_screen)
        check(not problems, f"콘솔 오류·CSP 위반·실패한 요청 없음 {problems[:5] if problems else ''}")
    finally:
        admin.patch("/tool-policies/calculator", json={"requires_approval": False})
        admin.patch("/tool-policies/get_current_time", json={"allowed_departments": None})
        cleanup(admin)
        browser.close()

if failed:
    print(f"\n실패 {len(failed)}건:\n  " + "\n  ".join(failed))
    sys.exit(1)
print("\n포털 운영 화면 E2E 통과")
