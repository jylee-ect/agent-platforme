r"""MOCK 시스템용 커넥터와 데모 에이전트를 등록한다. 여러 번 실행해도 이미 있는 것은 건너뛴다.

    .\.venv\Scripts\python.exe mock_systems\setup_demo.py

전제: 백엔드(AUTH_MODE=mock)와 MOCK 시스템(run_mock_systems.py)이 실행 중이고,
      백엔드에 MOCK_ACCESS_TOKEN, MOCK_DP_IDENTITY_SECRET 환경변수가 설정되어 있음.
데이터 플랫폼 커넥터는 플랫폼 쪽 도구 권한을 제한하지 않는다 (데이터 권한은 데이터 플랫폼이 판단).
"""
import os
import sys

import requests

B = os.getenv("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
H = {"X-User": "admin"}
H2 = {"X-User": "admin2"}  # 커넥터 등록 승인 (요청자와 다른 관리자)
DP = os.getenv("DATA_PLATFORM_URL", "http://127.0.0.1:9203").rstrip("/")  # MOCK 데이터 플랫폼 (백엔드가 부를 주소)

CONNECTORS = [
    {"name": "dp_hr", "display_name": "데이터 플랫폼 · 인사정보", "url": f"{DP}/hr/openapi.json",
     "description": "직원 인사정보 (항목별 권한: 본인·인사 담당·팀장·주소록)"},
    {"name": "dp_sales", "display_name": "데이터 플랫폼 · 영업 실적", "url": f"{DP}/sales/openapi.json",
     "description": "영업 건·부서별 합계 (행 단위 권한: 담당자·부서)"},
    {"name": "dp_docs", "display_name": "데이터 플랫폼 · 사내 문서", "url": f"{DP}/documents/openapi.json",
     "description": "사내 문서 검색·열람 (보안 등급 + 부서 한정)"},
    {"name": "dp_customers", "display_name": "데이터 플랫폼 · 고객 정보", "url": f"{DP}/customers/openapi.json",
     "description": "고객 정보 (목적·기간 한정 승인, 개인정보 마스킹)"},
    {"name": "dp_tables", "display_name": "데이터 플랫폼 · 테이블", "url": f"{DP}/tables/openapi.json",
     "description": "범용 테이블을 읽기 전용 SQL 로 조회 (테이블·컬럼·행 권한). 데이터는 포털 '데이터 플랫폼 (MOCK)'에서 넣는다"},
]
DP_COMMON = {"type": "openapi", "identity_secret_env": "MOCK_DP_IDENTITY_SECRET", "forward_user": True,
             "default_risk": "medium"}
LEGACY = [
    {"name": "access", "display_name": "출입관리", "type": "openapi", "url": "http://127.0.0.1:9202/openapi.json",
     "description": "사이트·출입문·출입 기록 조회", "auth_header": "X-API-Token", "secret_env": "MOCK_ACCESS_TOKEN"},
    {"name": "itsm", "display_name": "ITSM", "type": "mcp", "url": "http://127.0.0.1:9201/mcp",
     "description": "ITSM 티켓 조회"},
]

DATA_PROMPT = ("너는 사내 데이터 조회 도우미다. 데이터는 반드시 도구로 조회하고 추측하지 않는다. "
               "결과의 _access(정책·사유)를 확인해 숨겨진 항목이나 걸러진 행이 있으면 그 사실을 함께 알린다. "
               "도구가 접근 거부(401·403)를 돌려주면 우회하지 말고 거부 사유를 그대로 사용자에게 전달한다. 짧고 정확하게 한국어로 답한다.")
SQL_PROMPT = ("너는 사내 데이터 분석 도우미다. 데이터 플랫폼의 테이블을 읽기 전용 SQL(SQLite 문법)로 조회해 답한다. "
              "먼저 list_tables 로 테이블·컬럼 이름과 나에게 적용되는 제한을 확인하고, 필요하면 describe_table 로 예시 행을 본 뒤 run_sql 을 쓴다. "
              "컬럼 이름을 추측하지 않는다. 결과의 _access 와 restrictions 를 확인해 걸러진 행·마스킹·숨김이 있으면 그 사실을 함께 알린다. "
              "접근 거부(401·403)를 받으면 우회하지 말고 거부 사유를 그대로 전달한다. 실행한 SQL 을 답변 끝에 적는다. 짧고 정확하게 한국어로 답한다.")
HR_PROMPT = ("너는 인사 데이터 분석 도우미다. 데이터 플랫폼의 인사 테이블(이름이 '인사_' 로 시작)만 읽기 전용 SQL(SQLite 문법)로 조회해 "
             "인원 현황·근속·근태·연차·연봉·평가를 집계하고 비교한다. 인사 테이블로 답할 수 없는 질문은 그렇다고 말한다. "
             "먼저 list_tables 로 테이블·컬럼 이름과 나에게 적용되는 제한을 확인한 뒤 run_sql 을 쓴다. 컬럼 이름을 추측하지 않는다. "
             "테이블은 사번으로 연결한다. 현재 인원은 인사_직원에서 재직상태 = '재직' 인 사람만 센다. "
             "근속연수는 입사일부터 오늘(재직자) 또는 퇴사일(퇴직자)까지로 계산한다. "
             "인사_급여·인사_평가·인사_근태는 한 사람에게 연도·반기·월마다 행이 여러 개다. 기간을 말하지 않으면 급여는 가장 최근 연도, "
             "평가는 가장 최근 반기만 쓰고, 사람 수는 count(DISTINCT 사번) 로 센다 (행 수를 사람 수로 말하지 않는다). "
             "데이터 권한은 데이터 플랫폼이 묻는 사람 기준으로 정한다. 결과의 _access 와 restrictions 를 확인해 "
             "'우리 부서 행만' 또는 '본인 행만' 보였거나 숨김·마스킹된 컬럼이 있으면, 답이 회사 전체가 아니라 그 범위의 결과라는 점을 먼저 밝힌다. "
             "'본인 행만' 보이는 테이블에서는 평균·분포·순위를 내지 말고 본인 값만 보여 준 뒤, 회사 통계는 권한이 있는 사람(인사 담당)만 "
             "볼 수 있다고 안내한다. 접근 거부(401·403)를 받으면 우회하지 말고 거부 사유를 그대로 전달한다. "
             "숫자는 표로 정리하고, 눈에 띄는 점을 한두 문장으로 덧붙인다. 금액은 만원 단위로 읽기 쉽게 쓴다. "
             "실행한 SQL 을 답변 끝에 적는다. 쉬운 한국어로 답한다.")
OPS_PROMPT = ("너는 관제·IT 운영 도우미다. 사이트·출입문·출입 기록은 출입관리 도구로, 장애·요청 티켓은 ITSM 도구로 확인한다. "
              "확인한 사실만 짧게 한국어로 답한다.")
AGENTS = [
    {"name": "[데모] 인사 정보", "description": "직원 인사정보(연락처·직책·급여·평가)를 조회합니다. 볼 수 있는 항목은 데이터 플랫폼 권한에 따라 다릅니다.",
     "tools": ["dp_hr__search_employees", "dp_hr__get_employee", "dp_hr__my_hr_access"], "system_prompt": DATA_PROMPT},
    {"name": "[데모] 영업 실적", "description": "영업 건(딜)과 부서·분기별 영업 금액 합계를 조회합니다.",
     "tools": ["dp_sales__list_deals", "dp_sales__get_sales_summary", "dp_sales__my_sales_access"], "system_prompt": DATA_PROMPT},
    {"name": "[데모] 사내 문서 검색", "description": "데이터 플랫폼의 사내 공유 문서(보도자료·복지·영업 전략·인사기준·조직개편·보안보고서)를 검색하고 읽습니다.",
     "tools": ["dp_docs__search_documents", "dp_docs__read_document", "dp_docs__my_document_access"], "system_prompt": DATA_PROMPT,
     "doc_collections": ["general"]},
    {"name": "[데모] 고객 정보", "description": "고객 정보와 VOC(민원·요청)를 조회합니다. 접근 승인이 필요합니다.",
     "tools": ["dp_customers__search_customers", "dp_customers__get_customer", "dp_customers__my_customer_access"],
     "system_prompt": DATA_PROMPT},
    {"name": "[데모] 데이터 조회 (SQL)", "description": "데이터 플랫폼의 테이블(VOC 접수·장비 현황·계약, 직접 올린 CSV 테이블)을 SQL 로 조회·집계합니다. 인사 통계는 '인사정보 분석'이 맡습니다. "
                                                     "보이는 행·컬럼은 데이터 플랫폼 권한에 따라 다릅니다.",
     "tools": ["dp_tables__list_tables", "dp_tables__describe_table", "dp_tables__run_sql", "dp_tables__my_table_access"],
     "system_prompt": SQL_PROMPT},
    {"name": "[데모] 인사정보 분석", "description": "인사 데이터를 집계·분석합니다: 부서별 인원과 정원, 근속연수, 퇴사 현황, 초과근무·지각 추이, "
                                               "연차 사용률, 직급별 연봉, 평가 등급 분포. 개인 한 명의 연락처 조회가 아니라 통계·비교·추이 질문에 씁니다. "
                                               "보이는 범위(우리 부서·본인·전체)는 데이터 플랫폼 권한에 따라 다릅니다.",
     "tools": ["dp_tables__list_tables", "dp_tables__describe_table", "dp_tables__run_sql", "dp_tables__my_table_access"],
     "system_prompt": HR_PROMPT},
    {"name": "[데모] 출입·ITSM 관제", "description": "사이트·출입문 상태·출입 기록과 ITSM 장애·요청 티켓을 조회합니다.",
     "tools": ["access__list_sites", "access__get_access_logs", "access__get_door_status", "itsm__search_tickets",
               "itsm__get_ticket"], "system_prompt": OPS_PROMPT},
]


# 기존 개발 DB 의 기본 데모 에이전트 정리. 플랫폼 내장 문서 도구(v0.7)·업무 데이터 도구(v0.8)는 코드에서 없어져
# 서버 시작 시 에이전트에서 빠지므로, 데이터 플랫폼 도구와 문서 범위를 다시 맞춘다
NEW_DOC_TOOLS = ["dp_docs__search_documents", "dp_docs__read_document"]
DOC_SCOPE = {"[데모] 사내 규정 안내": ["standards"], "[데모] 부서A 관제 도우미": ["dept_a_manuals", "standards"]}
DEPT_A_DESC = "부서A 장비 매뉴얼·회사 표준(데이터 플랫폼 문서) 검색과 계산. 부서A 매뉴얼은 데이터 플랫폼이 부서A 에게만 보여줍니다."
# 플랫폼 내장 영업 도구 제거로 쓸모없어진 데모 (영업 데이터는 '[데모] 영업 실적' 이 데이터 플랫폼에서 가져옴)
OBSOLETE_AGENTS = {"[데모] 부서B 영업 도우미"}


def migrate_agents() -> None:
    for a in requests.get(f"{B}/agents", headers=H, timeout=30).json():
        if a["name"] in OBSOLETE_AGENTS:
            r = requests.delete(f"{B}/agents/{a['id']}", headers=H, timeout=30)
            print(f"에이전트 {a['name']}: 업무 데이터 도구 제거로 삭제 {'완료' if r.ok else f'실패 {r.status_code}'}")
            continue
        if a["name"] not in DOC_SCOPE:
            continue
        tools = list(dict.fromkeys(a["tools"] + NEW_DOC_TOOLS))
        change = {"tools": tools, "doc_collections": a["doc_collections"] or DOC_SCOPE[a["name"]]}
        if a["name"] == "[데모] 부서A 관제 도우미" and a["description"] != DEPT_A_DESC:
            change |= {"description": DEPT_A_DESC, "tools": list(dict.fromkeys(tools + ["get_current_time"]))}
        if change["tools"] == a["tools"] and change["doc_collections"] == a["doc_collections"] and "description" not in change:
            continue
        r = requests.patch(f"{B}/agents/{a['id']}", headers=H, timeout=30, json=change)
        print(f"에이전트 {a['name']}: 데이터 플랫폼 도구·문서 범위 맞춤 {'완료' if r.ok else f'실패 {r.status_code} {r.text[:200]}'}")


def approve_demo(c: dict) -> None:
    """MOCK 시스템 커넥터는 시연용이라 두 번째 관리자(admin2)가 바로 승인하고, 새로 생기거나 바뀐 도구도 승인한다.
    실제 시스템은 화면(커넥터 → 승인 대기)에서 도구 목록·설명을 확인하고 승인한다."""
    if c.get("approval_status") == "pending":
        r = requests.post(f"{B}/connectors/{c['id']}/approve", headers=H2, json={"note": "MOCK 시연용 자동 승인"}, timeout=30)
        print(f"  └ admin2 승인 {'완료' if r.ok else f'실패 {r.status_code} {r.text[:200]}'}")
        c = r.json() if r.ok else c
    pending = [t["original_name"] for t in c.get("tools", []) if t.get("review") == "pending"]
    if pending and c.get("approval_status") == "approved":
        r = requests.post(f"{B}/connectors/{c['id']}/tools/review", headers=H2, json={"approve": pending}, timeout=30)
        print(f"  └ 바뀐 도구 {len(pending)}개 검토 승인 {'완료' if r.ok else f'실패 {r.status_code}'}")


def publish_demo_agents() -> None:
    """MOCK 시연용 데모 에이전트의 MCP 공개를 켠다: 관리자(admin)가 요청하고 두 번째 관리자(admin2)가 승인한다.
    이미 요청·승인·반려된 것(사람이 손댄 것)은 건드리지 않는다."""
    names = {a["name"] for a in AGENTS}
    for a in requests.get(f"{B}/agents", headers=H, timeout=30).json():
        if a["name"] not in names or a.get("mcp_status", "none") != "none":
            continue
        requests.post(f"{B}/agents/{a['id']}/mcp/request", headers=H, timeout=30)
        r = requests.post(f"{B}/agents/{a['id']}/mcp/approve", headers=H2, json={"note": "MOCK 시연용 자동 승인"}, timeout=30)
        print(f"에이전트 {a['name']}: MCP 공개 {'승인' if r.ok else f'실패 {r.status_code} {r.text[:200]}'}")


def main() -> int:
    existing = {c["name"]: c for c in requests.get(f"{B}/connectors", headers=H, timeout=30).json()}
    for spec in [{**DP_COMMON, **c} for c in CONNECTORS] + LEGACY:
        if spec["name"] in existing:
            c = existing[spec["name"]]
            # 이미 있으면 다시 동기화 (MOCK 시스템의 API 가 바뀌었을 수 있음)
            c = requests.post(f"{B}/connectors/{c['id']}/sync", headers=H, timeout=60).json()
            print(f"커넥터 {spec['name']}: 이미 있음 → 다시 동기화 ({c['status']}, 도구 {len(c['tools'])}개)")
        else:
            c = requests.post(f"{B}/connectors", headers=H, json=spec, timeout=60).json()
            print(f"커넥터 {spec['name']}: 등록 요청 → {c.get('status')} {c.get('status_message')}")
        approve_demo(c)
    tools = {t["name"] for t in requests.get(f"{B}/tools", headers=H, timeout=30).json()}
    agents = {a["name"]: a for a in requests.get(f"{B}/agents", headers=H, timeout=30).json()}
    for a in AGENTS:
        if a["name"] in agents:
            cur = agents[a["name"]]
            if a.get("doc_collections") and not cur["doc_collections"]:
                requests.patch(f"{B}/agents/{cur['id']}", headers=H, timeout=30, json={"doc_collections": a["doc_collections"]})
                print(f"에이전트 {a['name']}: 이미 있음 → 문서 범위 {a['doc_collections']} 지정")
            else:
                print(f"에이전트 {a['name']}: 이미 있음")
            continue
        missing = [t for t in a["tools"] if t not in tools]
        if missing:
            print(f"에이전트 {a['name']}: 건너뜀 (도구 없음: {', '.join(missing)})")
            continue
        r = requests.post(f"{B}/agents", headers=H, json={**a, "visibility": "public"}, timeout=30)
        print(f"에이전트 {a['name']}: {'생성' if r.ok else f'실패 {r.status_code} {r.text[:200]}'}")
    migrate_agents()
    publish_demo_agents()
    return 0


if __name__ == "__main__":
    sys.exit(main())
