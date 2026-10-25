r"""거버넌스 단위 테스트 (서버 불필요, GPT 호출 없음).

    .\.venv\Scripts\python.exe tests\unit_governance.py
"""
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.guardrails import mask_pii  # noqa: E402
from app.knowledge import DocAccessDenied, get_source  # noqa: E402
from app.policy import (  # noqa: E402
    ToolPolicyView, can_attach_tool, can_create_agent, can_edit_agent, can_read_classification, can_use_tool,
    can_view_agent, tool_denial_reason,
)
from app.tools import REGISTRY  # noqa: E402
from app.tools.builtin import check_public_url  # noqa: E402

failed = 0


def check(cond, msg):
    global failed
    print(("PASS " if cond else "FAIL ") + msg)
    failed += not cond


def raises(fn, *args):
    try:
        fn(*args)
    except Exception:
        return True
    return False


admin = NS(id=1, username="u_admin", role="admin", clearance="confidential", department="플랫폼팀")
builder = NS(id=2, username="u_a", role="builder", clearance="internal", department="부서A")
same_dept = NS(id=3, username="u_a2", role="user", clearance="internal", department="부서A")
other_dept = NS(id=4, username="u_b", role="user", clearance="public", department="부서B")
builder_b = NS(id=5, username="u_b_builder", role="builder", clearance="internal", department="부서B")

# --- 역할 ---
check(can_create_agent(admin) and can_create_agent(builder) and not can_create_agent(same_dept), "에이전트 생성: admin·builder 만")

# --- 도구 사용 권한 (요청자 기준) ---
def pol(roles=None, depts=None, enabled=True):
    return ToolPolicyView(name="t", risk="medium", allowed_roles=roles, allowed_departments=depts, enabled=enabled)

everyone, admin_only, dept_a = pol(), pol(roles=["admin"]), pol(depts=["부서A"])
check(all(can_use_tool(u, everyone) for u in (admin, builder, same_dept, other_dept)), "제한 없는 도구: 모두 사용")
check(can_use_tool(admin, admin_only) and not can_use_tool(builder, admin_only), "관리자 전용 도구: admin 만")
check(can_use_tool(same_dept, dept_a) and not can_use_tool(other_dept, dept_a) and not can_use_tool(admin, dept_a),
      "부서A 전용 도구: 부서A 만 (관리자도 부서가 다르면 불가)")
check(not can_use_tool(admin, pol(enabled=False)) and "중지" in tool_denial_reason(admin, pol(enabled=False)),
      "사용 중지(kill switch): 누구도 사용 불가")
check("부서A" in tool_denial_reason(other_dept, dept_a), "거부 사유에 허용 부서 표시")
check(can_attach_tool(admin, dept_a) and can_attach_tool(builder, dept_a) and not can_attach_tool(builder_b, dept_a),
      "부착: 관리자는 모두, 제작자는 본인이 쓸 수 있는 도구만")
check(not can_attach_tool(same_dept, everyone), "user 는 도구를 붙일 수 없음 (에이전트 생성 권한 없음)")

# --- 개인별 도구 권한 (사용 중지 > 개인 차단 > 개인 허용 > 역할·부서) ---
dept_a_with = ToolPolicyView(name="t", risk="medium", allowed_roles=None, allowed_departments=["부서A"], enabled=True,
                             user_allow={other_dept.id}, user_deny={same_dept.id})
check(can_use_tool(other_dept, dept_a_with), "개인 허용: 다른 부서라도 사용 가능")
check(not can_use_tool(same_dept, dept_a_with) and tool_denial_reason(same_dept, dept_a_with) == "개인별 차단",
      "개인 차단: 같은 부서라도 사용 불가")
check(can_use_tool(builder, dept_a_with), "개인 설정 없는 사용자는 부서 규칙 그대로")
dept_a_with.enabled = False
check(not can_use_tool(other_dept, dept_a_with), "사용 중지는 개인 허용보다 우선")

# --- 에이전트 개인 공유 ---
shared = NS(owner_id=builder.id, owner=builder, visibility="private", shared_users=["u_b"])
check(can_view_agent(other_dept, shared) and not can_view_agent(same_dept, shared), "개인 공유: 지정한 사람만 (private 이어도)")

# --- 스케줄 다음 실행 시각 ---
from datetime import datetime, timedelta, timezone  # noqa: E402

from app.scheduler import compute_next_run  # noqa: E402

now = datetime(2026, 10, 25, 1, 30, tzinfo=timezone.utc)
check(compute_next_run(NS(schedule_type="interval", interval_minutes=30), now) == now + timedelta(minutes=30), "interval: +N분")
nxt = compute_next_run(NS(schedule_type="daily", daily_time="09:00"), now)
local_now = now.astimezone()
check(nxt > now and nxt.astimezone().strftime("%H:%M") == "09:00" and nxt - now <= timedelta(days=1),
      f"daily: 다음 09:00 (현지) → {nxt.astimezone():%Y-%m-%d %H:%M}")
past = now - timedelta(hours=1)
check(compute_next_run(NS(schedule_type="once", run_at=past, last_run_at=None), now) == past
      and compute_next_run(NS(schedule_type="once", run_at=past, last_run_at=now), now) is None,
      "once: 아직 안 돌았으면 run_at, 돌았으면 끝")
check(REGISTRY["fetch_url"].roles == ("admin",) and REGISTRY["get_platform_status"].roles == ("admin",)
      and REGISTRY["get_security_alarm_summary"].departments == ("부서A",)
      and REGISTRY["get_sales_pipeline"].departments == ("부서B",) and REGISTRY["calculator"].roles is None,
      "MOCK 도구 기본 권한 (관리자 전용 2, 부서A 1, 부서B 1, 전체 나머지)")

# --- 에이전트 공개 범위 ---
def agent(vis):
    return NS(owner_id=builder.id, owner=builder, visibility=vis, shared_users=None)

check(not can_view_agent(same_dept, agent("private")) and can_view_agent(builder, agent("private"))
      and can_view_agent(admin, agent("private")), "private: 소유자·관리자만")
check(can_view_agent(same_dept, agent("department")) and not can_view_agent(other_dept, agent("department")),
      "department: 같은 부서만")
check(can_view_agent(other_dept, agent("public")), "public: 전체")
check(can_view_agent(other_dept, agent(None)) is False, "visibility 미지정(NULL)은 private 취급")
check(can_edit_agent(builder, agent("public")) and not can_edit_agent(same_dept, agent("public")), "수정: 소유자·관리자만")

# --- 열람 등급 ---
check(can_read_classification(same_dept, "internal") and not can_read_classification(same_dept, "confidential"),
      "internal 사용자는 confidential 열람 불가")
check(can_read_classification(admin, "unknown-level") and not can_read_classification(same_dept, "unknown-level"),
      "알 수 없는 등급은 confidential 로 취급 (fail-closed)")

# --- 개인정보 마스킹 ---
text, found = mask_pii("주민번호는900101-1234567이고 카드 1234-5678-9012-3456, 연락처 010-1234-5678")
check(found == {"주민등록번호": 1, "카드번호": 1, "휴대폰번호": 1} and "1234567" not in text and "5678-9012" not in text,
      f"PII 마스킹: {text}")
check(mask_pii("주문번호 2026102400123 / 금액 1,234,000원 / 2026-10-24")[1] == {}, "일반 숫자는 마스킹하지 않음")
check(mask_pii("9001011234567")[1] == {"주민등록번호": 1} and mask_pii("01012345678")[1] == {"휴대폰번호": 1},
      "구분자 없는 주민번호·휴대폰번호도 마스킹")

# --- SSRF ---
for url in ["http://127.0.0.1:8000/health", "http://localhost/", "http://10.0.0.5/", "http://192.168.0.1/",
            "http://169.254.169.254/latest/meta-data", "http://[::1]/", "file:///etc/passwd"]:
    check(raises(check_public_url, url), f"SSRF 차단: {url}")
check(not raises(check_public_url, "https://example.com/"), "공인 주소 허용: https://example.com/")

# --- 표준 문서 (llms.txt) ---
src = get_source()
all_ids = {d.id for d in src.list_docs(admin)}
check(all_ids == {"AI-001", "DATA-001", "SEC-001", "SEC-002", "DEV-001", "OPS-001", "DOC-001"}, f"문서 7건 로드: {sorted(all_ids)}")
check("OPS-001" not in {d.id for d in src.list_docs(same_dept)}, "internal 사용자 목록에 대외비 문서 없음")
check({d.id for d in src.list_docs(other_dept)} == {"DOC-001"}, "public 사용자는 공개 문서만")
check(raises(src.get, "OPS-001", same_dept), "대외비 문서 본문 접근 차단")
try:
    src.get("OPS-001", same_dept)
except DocAccessDenied as e:
    check(e.doc.classification == "confidential", "DocAccessDenied 에 문서 등급 포함")
idx = src.index_text(same_dept)
check(idx.startswith("# 회사 표준 문서") and "OPS-001" not in idx and "1건은 표시하지 않음" in idx, "llms.txt 인덱스 필터링")
hits = src.search("개인정보 마스킹", same_dept)
check(hits and hits[0]["id"] == "SEC-002", f"검색: {[h['id'] for h in hits]}")

print("\n" + ("ALL PASSED" if not failed else f"{failed} FAILED"))
sys.exit(1 if failed else 0)
