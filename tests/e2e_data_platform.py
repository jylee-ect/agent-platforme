r"""데이터 플랫폼 권한 시나리오 E2E. 데이터 권한은 플랫폼이 아니라 MOCK 데이터 플랫폼이 판단하는지 확인한다.

    .\.venv\Scripts\python.exe mock_systems\run_mock_systems.py
    $env:MOCK_ACCESS_TOKEN = "mock-access-token"; $env:MOCK_DP_IDENTITY_SECRET = "mock-identity-secret"; .\run_backend.ps1
    .\.venv\Scripts\python.exe tests\e2e_data_platform.py

앞부분은 데이터 플랫폼을 직접 호출(서명 토큰을 테스트가 만듦), 뒷부분은 플랫폼 에이전트를 통해 호출한다 (실제 GPT 2회).
"""
import sys
import time

import requests

from _common import PREFIX, ROOT, Client, check, cleanup, register_connector, wait_backend

sys.path.insert(0, str(ROOT / "backend"))
from app.identity import HEADER_NAME, sign  # noqa: E402

DP = "http://127.0.0.1:9203"
SECRET = "mock-identity-secret"


def as_user(username: str, secret: str = SECRET, ttl: int = 60) -> dict:
    return {HEADER_NAME: sign({"sub": username}, secret, ttl)}


def get(path: str, username: str | None, **kw):
    return requests.get(DP + path, headers=as_user(username) if username else kw.pop("headers", {}), timeout=10, **kw)


for _ in range(30):
    try:
        requests.get(DP + "/", timeout=2)
        break
    except requests.ConnectionError:
        time.sleep(1)
else:
    check(False, "MOCK 데이터 플랫폼 실행 확인 (mock_systems\\run_mock_systems.py)")
wait_backend()
# 시험 콘솔에서 바꾼 권한이 남아 있으면 기본 시나리오로 되돌린다 (아래 기대값은 기본 시나리오 기준)
check(requests.post(DP + "/console/iam/reset", timeout=10).json()["edited"] is False, "권한(IAM) 기본 시나리오로 초기화")

# ---------- 신원 확인 (위조·만료·미등록·정지) ----------
r = requests.get(DP + "/hr/employees", timeout=10)
check(r.status_code == 401 and r.json()["detail"]["error"] == "identity_required", "서명 토큰 없음 → 401")
r = requests.get(DP + "/hr/employees", headers={"X-Forwarded-User": "user_b"}, timeout=10)
check(r.status_code == 401, "X-Forwarded-User 헤더만으로 행세 → 401 (일반 헤더는 신뢰 안 함)")
check(requests.get(DP + "/hr/employees", headers=as_user("user_b", "wrong-secret"), timeout=10).status_code == 401,
      "다른 비밀값으로 서명(위조) → 401")
tampered = as_user("user_a2")
head, body, sig = tampered[HEADER_NAME].split(".")
forged = sign({"sub": "user_b"}, SECRET).split(".")[1]
check(requests.get(DP + "/hr/employees", headers={HEADER_NAME: f"{head}.{forged}.{sig}"}, timeout=10).status_code == 401,
      "토큰 내용(사용자) 바꿔치기 → 401")
check(requests.get(DP + "/hr/employees", headers=as_user("user_b", ttl=-120), timeout=10).status_code == 401, "만료 토큰 → 401")
r = get("/hr/employees", PREFIX + "nobody")
check(r.status_code == 403 and r.json()["detail"]["policy"] == "AUTH-2", "데이터 플랫폼 미등록 사용자 → 403")
r = get("/sales/summary", "user_c")
check(r.status_code == 403 and r.json()["detail"]["policy"] == "AUTH-3", "데이터 권한 정지 사용자(user_c) → 403 (집계도 불가)")

# ---------- ① 인사정보: 항목 단위 ----------
emps = {e["employee_id"]: e for e in get("/hr/employees", "user_b").json()["employees"]}
check(len(emps) == 7 and all("salary" in e for e in emps.values()), "인사 담당(user_b): 전 직원 급여·평가까지")
emps = {e["employee_id"]: e for e in get("/hr/employees", "user_a").json()["employees"]}
check("phone" in emps["E1002"] and "salary" not in emps["E1002"] and "phone" not in emps["E2001"],
      "팀장(user_a): 같은 부서 연락처까지, 급여 불가, 다른 부서는 주소록만")
emps = {e["employee_id"]: e for e in get("/hr/employees", "user_a2").json()["employees"]}
check("salary" in emps["E1002"] and "phone" not in emps["E1001"], "사원(user_a2): 본인은 전체, 팀장 정보는 주소록만")
r = get("/hr/employees/E1001", "admin").json()
check("salary" in r["employee"]["hidden_fields"] and r["_access"]["decision"] == "filter",
      "플랫폼 관리자도 데이터 권한은 없음 (직무 분리)")

# ---------- ② 영업: 행 단위 ----------
deals = get("/sales/deals", "user_a").json()["deals"]
check(len(deals) == 4 and {d["department"] for d in deals} == {"부서A"}, "영업 팀장(user_a): 부서A 전체 4건")
deals = get("/sales/deals", "user_a2").json()
check({d["owner"] for d in deals["deals"]} == {"E1002"} and len(deals["deals"]) == 2 and deals["_access"]["decision"] == "filter",
      "영업 사원(user_a2): 본인 담당 2건만 (filter)")
r = get("/sales/deals", "user_b")
check(r.status_code == 403 and r.json()["detail"]["policy"] == "SALES-0", "영업 권한 없음(user_b): 상세 403")
check(get("/sales/summary", "user_b").status_code == 200, "영업 권한 없어도 부서별 합계는 조회 (집계 공개)")

# ---------- ③ 문서: 등급 + 부서 한정 ----------
ids = lambda u: {d["doc_id"] for d in get("/documents/search", u, params={"collections": "general"}).json()["documents"]}  # noqa: E731
a, b, a2 = ids("user_a"), ids("user_b"), ids("user_a2")
check("DOC-003" in a and "DOC-004" not in a and "DOC-006" not in a, "user_a(대외비·부서A): 부서A 전략 O, 부서B 인사기준 X, 극비 X")
check("DOC-004" in b and "DOC-003" not in b, "user_b(대외비·부서B): 같은 등급이어도 부서 한정 문서는 자기 부서만")
check(a2 == {"DOC-001", "DOC-002"}, f"user_a2(사내 등급): 공개·사내 문서만 {sorted(a2)}")
r = get("/documents/read/DOC-004", "user_a")
check(r.status_code == 403 and r.json()["detail"]["policy"] == "DOC-2 부서 한정", "부서 한정 문서 직접 열람 → 403 (사유 포함)")
r = get("/documents/read/DOC-006", "user_b")
check(r.status_code == 403 and r.json()["detail"]["policy"] == "DOC-1 보안 등급", "등급 초과 문서 열람 → 403")

# ---------- ③-2 문서 컬렉션 · 본문 조각 검색 ----------
cols = {c["id"]: c for c in get("/documents/collections", "user_a2").json()["collections"]}
check({k: v["documents"] for k, v in cols.items()} == {"standards": 6, "general": 2, "dept_a_manuals": 1, "dept_b_manuals": 0}
      and cols["dept_a_manuals"]["can_upload"] and not cols["standards"]["can_upload"],
      f"컬렉션별 볼 수 있는 문서 수·올리기 가능 여부 (user_a2): {[(k, v['documents']) for k, v in cols.items()]}")
r = get("/documents/search", "user_a2", params={"q": "보안사고는 몇 분 안에 신고해야 해", "collections": "standards"}).json()
check(r["passages"] and r["passages"][0]["doc_id"] == "SEC-001" and "30분" in r["passages"][0]["text"],
      "본문 조각 검색: 질문 → 관련 조각 (SEC-001 30분)")
q = {"q": "장애 등급 P1 복구 목표", "collections": "standards"}
r_a2, r_a = get("/documents/search", "user_a2", params=q).json(), get("/documents/search", "user_a", params=q).json()
check("OPS-001" not in {p["doc_id"] for p in r_a2["passages"]} and r_a2["hidden_count"] >= 1
      and "OPS-001" in {p["doc_id"] for p in r_a["passages"]}, "조각 검색에도 등급 적용 (OPS-001: user_a2 제외, user_a 포함)")
check(get("/documents/search", "user_a2", params={"collections": "nope"}).status_code == 404, "없는 컬렉션 → 404")

# ---------- ③-3 문서 포털: 사람이 데이터 플랫폼에 직접 올림 ----------
import io  # noqa: E402

import docx  # noqa: E402

PORTAL = DP + "/portal/api"
KEY = "냉각팬교체주기"  # 업로드 문서에만 있는 낱말


def upload(user, collection, classification="internal", departments="", name="t.txt", data=None, title=None):
    data = data if data is not None else f"# 시험 문서\n\n{KEY} 는 14일이다. (zz_test 업로드)".encode()
    return requests.post(PORTAL + "/upload", headers={"X-DP-User": user} if user else {}, timeout=10,
                         data={"collection": collection, "title": title or PREFIX + name, "classification": classification,
                               "departments": departments}, files={"file": (name, data)})


uploaded = []
try:
    check(upload(None, "dept_a_manuals").status_code == 401, "포털: 로그인 없음 → 401")
    check(upload("user_c", "dept_a_manuals").status_code == 403, "포털: 권한 정지 사용자 → 403")
    r = upload("user_a2", "dept_b_manuals")
    check(r.status_code == 403 and r.json()["detail"]["policy"] == "DOC-U2 부서 컬렉션", "올리기: 다른 부서 컬렉션 → 403")
    r = upload("user_a2", "standards")
    check(r.status_code == 403 and r.json()["detail"]["policy"] == "DOC-U1 회사 공용 컬렉션", "올리기: 회사 공용 컬렉션은 문서 관리자만")
    r = upload("user_a2", "dept_a_manuals", classification="confidential")
    check(r.status_code == 403 and r.json()["detail"]["policy"] == "DOC-U3 등급 상한", "올리기: 내 등급(사내)보다 높은 등급 → 403")
    check(upload("user_a2", "dept_a_manuals", name="x.exe").status_code == 422, "올리기: 지원하지 않는 형식 → 422")
    buf = io.BytesIO()
    d = docx.Document()
    d.add_heading("시험 매뉴얼", 1)
    d.add_paragraph(f"{KEY} 는 14일이다. 교체 후 관제 화면에서 온도를 확인한다.")
    d.save(buf)
    r = upload("user_a2", "dept_a_manuals", departments="부서A", name="manual.docx", data=buf.getvalue())
    check(r.status_code == 200 and r.json()["document"]["doc_id"].startswith("UP-") and r.json()["chunks"] >= 1,
          f"올리기: 부서A 사원이 부서A 컬렉션에 Word 문서 ({r.status_code})")
    doc_a = r.json()["document"]["doc_id"]
    uploaded.append(doc_a)
    hit = lambda u: {p["doc_id"] for p in get("/documents/search", u, params={"q": KEY}).json()["passages"]}  # noqa: E731
    check(doc_a in hit("user_a") and doc_a not in hit("user_b"), "올린 문서: 바로 검색됨 (부서A O, 부서 한정이라 부서B X)")
    r = upload("docs_admin", "standards", name="std.md")
    check(r.status_code == 200, "올리기: 문서 관리자는 회사 공용 컬렉션 가능")
    uploaded.append(r.json()["document"]["doc_id"])
    check(r.json()["document"]["doc_id"] in hit("user_b"), "부서 한정 없는 사내 문서는 다른 부서도 검색")
    dele = lambda u, i: requests.delete(f"{PORTAL}/docs/{i}", headers={"X-DP-User": u}, timeout=10)  # noqa: E731
    check(dele("user_b", doc_a).status_code == 403 and dele("user_a2", "SEC-001").status_code == 403,
          "삭제: 남의 문서·기본 문서 불가")
    check(dele("user_a2", doc_a).status_code == 200 and doc_a not in hit("user_a"), "삭제: 올린 사람 → 검색에서도 사라짐")
    uploaded.remove(doc_a)
    me = requests.get(PORTAL + "/me", headers={"X-DP-User": "user_a2"}, timeout=10).json()
    check(me["levels"] == ["public", "internal"] and any(c["id"] == "dept_a_manuals" and c["can_upload"] for c in me["collections"]),
          "포털 내 정보: 올릴 수 있는 등급·컬렉션")
    check(requests.get(DP + "/portal", timeout=10).status_code == 200, "포털 화면 응답")
finally:
    for i in uploaded:
        requests.delete(f"{PORTAL}/docs/{i}", headers={"X-DP-User": "docs_admin"}, timeout=10)

# ---------- ④ 고객: 승인·마스킹·건수 ----------
r = get("/customers/search", "user_a").json()
check("****" in r["customers"][0]["phone"] and "*" in r["customers"][0]["name"], "승인(개인정보 제외) user_a: 이름·연락처 마스킹")
r = get("/customers/search", "user_b", params={"limit": 10}).json()
check("****" not in r["customers"][0]["phone"] and len(r["customers"]) == 5 and "CUS-3" in r["_access"]["reason"],
      "개인정보 승인 user_b: 원본 표시 + 한 번에 5건 제한")
r = get("/customers/search", "user_a2")
check(r.status_code == 403 and "만료" in r.json()["detail"]["reason"], "승인 만료 user_a2 → 403 (만료일 안내)")
check(get("/customers/search", "admin").status_code == 403, "승인 없음(관리자 포함) → 403")

log = requests.get(DP + "/audit/decisions", params={"limit": 200}, timeout=10).json()
check({"allow", "filter", "deny"} <= {d["decision"] for d in log}, "데이터 플랫폼 결정 로그에 허용·필터·거부 기록")

# ---------- 시험 콘솔 (화면 '데이터 플랫폼 (MOCK)' 이 쓰는 API) ----------
cat = requests.get(DP + "/console/catalog", timeout=10).json()
check({c["service"] for c in cat} == {"hr", "sales", "documents", "customers"}
      and any(c["path"] == "/employees/{employee_id}" and c["params"] for c in cat), f"콘솔: 서비스별 조회 API 목록 ({len(cat)}개)")


def console(user, service, path, **params):
    return requests.post(DP + "/console/call", json={"user": user, "service": service, "path": path, "params": params},
                         timeout=20).json()


r_a, r_b = console("user_a", "hr", "/employees/E1002"), console("user_c", "hr", "/employees/E1002")
check(r_a["status"] == 200 and "salary" not in r_a["body"]["employee"] and r_b["status"] == 403,
      "콘솔: 고른 사용자 신원으로 호출 → 같은 권한 판단 (팀장 연락처만·정지 403)")
check(console("", "sales", "/deals")["status"] == 401, "콘솔: 신원 없이 호출 → 401")
dec = requests.get(DP + "/audit/decisions", params={"user": "user_c", "limit": 1}, timeout=10).json()
check(dec and dec[0]["issuer"] == "dp-console", "콘솔 호출은 판단 기록에 발급자 dp-console 로 구분")
iam = requests.get(DP + "/console/iam", timeout=10).json()
users = {**iam["users"], "user_a2": {**iam["users"]["user_a2"], "clearance": "confidential"}}
r = requests.put(DP + "/console/iam", json={"users": users, "grants": iam["grants"]}, timeout=10).json()
check(r["edited"] and console("user_a2", "documents", "/my-access")["body"]["clearance"] == "대외비",
      "콘솔: 권한 편집 → 다음 요청부터 바로 적용 (user_a2 등급 상향)")
bad = requests.put(DP + "/console/iam", json={"users": {"x": {"clearance": "top", "status": "active"}}, "grants": []}, timeout=10)
check(bad.status_code == 422, "콘솔: 잘못된 등급 → 422 (저장 안 함)")
requests.post(DP + "/console/iam/reset", timeout=10)
check(console("user_a2", "documents", "/my-access")["body"]["clearance"] == "사내", "콘솔: 초기화 → 기본 시나리오 복귀")
raw = requests.get(DP + "/console/raw", timeout=10).json()
check(len(raw["employees"]) == 7 and "salary" in raw["employees"][0] and raw["documents"], "콘솔: 권한과 무관한 원본 데이터 (비교용)")

# ---------- 플랫폼을 통해: 플랫폼은 권한을 판단하지 않고 신원만 전달 ----------
admin, user_a, user_a2, user_b = Client("admin"), Client("user_a"), Client("user_a2"), Client("user_b")
cleanup(admin)
DOCS = PREFIX + "dpd"
try:
    c = register_connector(admin, {"name": DOCS, "display_name": "데이터 플랫폼 문서(테스트)", "type": "openapi",
                                        "url": DP + "/documents/openapi.json",
                                        "identity_secret_env": "MOCK_DP_IDENTITY_SECRET"})
    check(c["status"] == "ok" and c["identity_configured"] and c["resolved_base_url"] == DP + "/documents",
          f"데이터 플랫폼 커넥터 등록 (서명 비밀값 설정됨, 호출 주소 {c['resolved_base_url']})")
    read = f"{DOCS}__read_document"
    tools = {t["name"]: t for t in user_b.get("/tools").json()}
    check(tools[read]["can_use"] and tools[read]["allowed_departments"] is None, "플랫폼 도구 권한은 제한 없음 (모든 사용자 호출 가능)")
    agent = admin.post("/agents", json={
        "name": PREFIX + "문서", "visibility": "public", "tools": [read, f"{DOCS}__search_documents"],
        "system_prompt": "문서는 반드시 도구로 읽는다. 접근 거부(403)면 사유를 그대로 알린다. 짧게 답한다."}).json()

    def chat(client, msg):
        conv = client.post("/conversations", json={"agent_id": agent["id"]}).json()
        return client.post(f"/conversations/{conv['id']}/chat", json={"message": msg}).json()

    r = chat(user_a, "DOC-003 문서를 읽고 핵심만 알려줘")
    step = next((s for s in r["steps"] if s["tool"] == read), None)
    check(step and "HTTP 200" in step["result"] and "한빛물산" in step["result"], "user_a: 같은 에이전트로 부서A 문서 열람 성공")
    r = chat(user_b, "DOC-003 문서를 읽고 핵심만 알려줘")
    step = next((s for s in r["steps"] if s["tool"] == read), None)
    check(step and "HTTP 403" in step["result"] and "DOC-2" in step["result"], "user_b: 같은 에이전트·같은 도구지만 데이터 플랫폼이 403")
    check("부서" in r["reply"] or "권한" in r["reply"], f"user_b: 답변에 거부 사유 안내 — {r['reply'][:60]}")

    logs = [l for l in admin.get("/audit-logs", params={"action": "connector.call", "limit": 20}).json()
            if l["target_id"] == DOCS]
    check(any(l["username"] == "user_b" and l["outcome"] == "denied" and l["detail"]["http_status"] == 403 for l in logs)
          and any(l["username"] == "user_a" and l["outcome"] == "success" for l in logs),
          "플랫폼 감사: 데이터 플랫폼 거부는 denied(http_status 403)로 기록")
    dec = requests.get(DP + "/audit/decisions", params={"user": "user_b", "service": "documents"}, timeout=10).json()
    check(dec and dec[0]["decision"] == "deny" and dec[0]["via_agent_id"] == agent["id"],
          "데이터 플랫폼 결정 로그에 경유 에이전트 ID 기록 (서명 토큰 claims)")

    # ---------- 에이전트 문서 범위: 컬렉션을 고정하면 모델이 바꿀 수 없음 ----------
    scoped = admin.post("/agents", json={
        "name": PREFIX + "규정", "visibility": "public", "tools": [f"{DOCS}__search_documents", read],
        "doc_collections": ["standards"],
        "system_prompt": "규정은 문서 검색 도구로 찾고 근거 문서 ID 를 밝힌다. 짧게 답한다."}).json()
    check(scoped["doc_collections"] == ["standards"], "에이전트 문서 범위 저장")
    conv = user_a2.post("/conversations", json={"agent_id": scoped["id"]}).json()
    r = user_a2.post(f"/conversations/{conv['id']}/chat",
                     json={"message": "사내 공유 문서(general)에서 복지 제도를 찾아보고, 보안사고는 몇 분 안에 신고해야 하는지도 알려줘"}).json()
    searches = [s for s in r["steps"] if s["tool"] == f"{DOCS}__search_documents"]
    check(searches and all(s["arguments"].get("collections") == "standards" for s in searches) and "30" in r["reply"],
          f"문서 범위 고정: 모델이 general 을 요청해도 standards 에서만 검색 ({len(searches)}회), 답변 30분")
    if any(x["name"] == "dp_docs" for x in admin.get("/connectors").json()):
        cols = {x["id"]: x["documents"] for x in user_b.get("/doc-collections").json()}
        check(cols.get("dept_b_manuals") == 1 and cols.get("dept_a_manuals") == 0,
              "플랫폼 /doc-collections: 내 신원으로 데이터 플랫폼에 조회 (부서B → 부서B 매뉴얼만)")

    r = admin.patch(f"/connectors/{c['id']}", json={"identity_secret_env": "NO_SUCH_IDENTITY_ENV"}).json()
    check(r["identity_configured"] is False, "서명 비밀값 환경변수 없음 → identity_configured=false 표시")
finally:
    cleanup(admin)
