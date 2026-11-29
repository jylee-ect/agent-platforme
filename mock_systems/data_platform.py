r"""MOCK 데이터 플랫폼: 데이터 접근 권한을 '데이터 쪽'에서 판단하는 여러 시나리오.

    .\.venv\Scripts\python.exe mock_systems\data_platform.py      # http://127.0.0.1:9203

에이전트 플랫폼은 데이터 권한을 판단하지 않는다. 요청자 신원을 서명 토큰(X-Platform-Identity, JWT HS256)으로
보내면, 이 서버가 서명을 검증하고 자기 권한 정보(data_platform_iam.json)로 허용·거부·필터링·마스킹을 결정한다.

서비스 (각각 OpenAPI 명세가 있어 커넥터 1개로 등록)   권한 방식
  /hr         인사정보    /hr/openapi.json             열(필드) 단위: 본인 · 인사 담당 · 같은 부서 팀장 · 주소록
  /sales      영업 실적   /sales/openapi.json          행 단위: 담당자 본인 · 부서 · 전사 + 집계만 공개
  /documents  문서        /documents/openapi.json      컬렉션별 문서 검색(본문 조각)·열람. 보안 등급 + 부서 한정(need-to-know)
  /customers  고객 정보   /customers/openapi.json      목적·기간 한정 승인 + 개인정보 마스킹 + 조회 건수 제한
  /tables     범용 테이블 /tables/openapi.json         아무 컬럼의 테이블을 읽기 전용 SQL(SELECT)로 조회. 테이블·컬럼(숨김·마스킹)·행 권한
                                                       데이터는 화면(포털 '데이터 플랫폼 (MOCK)')이나 CSV 로 넣는다 (저장·권한 적용은 dp_tables)

공통: 서명 토큰 없음·위조·만료 401 / 데이터 플랫폼 미등록·권한 정지 403 / 모든 판단은 GET /audit/decisions 에 남음
      IAM 역할 security_officer(보안 담당자)는 다섯 서비스 모두 전체 열람 (점검용. 올리기·삭제 권한은 아님)

시험 콘솔 (/console/*, MOCK 전용 — 실제 데이터 플랫폼에는 없는 기능): 에이전트 플랫폼 화면의 '데이터 플랫폼 (MOCK)'
메뉴가 쓴다. 아무 사용자로 서비스를 호출해 보기(서명은 이 서버가 직접), 권한(IAM) 편집·초기화, 원본 데이터 보기.
IAM 편집 내용은 data_platform_store/iam.json 에 저장되고(있으면 이쪽 우선), 초기화하면 지워져 기본 시나리오로 돌아간다.

문서 올리기는 사람이 데이터 플랫폼 포털(http://127.0.0.1:9203/portal)에서 한다. 포털은 데이터 플랫폼 자체 로그인
(MOCK: X-DP-User 헤더)을 쓰고, 에이전트 플랫폼을 거치지 않는다. 에이전트는 /documents API 로 검색·열람만 한다.
환경변수: MOCK_DP_IDENTITY_SECRET(서명 비밀값, 기본 mock-identity-secret, 백엔드와 같아야 함),
         MOCK_DP_TRUST_HEADERS=true 면 서명 없이 X-Forwarded-User 도 믿음 (위조 위험 시연용, 기본 false)
실제 시스템이 아니며 모든 데이터는 가짜다.
"""
import base64
import copy
import hashlib
import hmac
import json
import os
import time
from collections import Counter, deque
from urllib.parse import quote
from datetime import date, datetime
from pathlib import Path

import httpx
import uvicorn
from fastapi import Body, Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from dp_docstore import ALLOWED_EXT, STORE_DIR, DocStore
from dp_tables import FULL_ACCESS_ROLE, QueryDenied, TableError, TableStore

PORT = int(os.getenv("MOCK_DP_PORT", "9203"))
SECRET = os.getenv("MOCK_DP_IDENTITY_SECRET", "mock-identity-secret")
TRUST_HEADERS = os.getenv("MOCK_DP_TRUST_HEADERS", "false").lower() in ("1", "true", "yes")
IAM_FILE = Path(__file__).resolve().parent / "data_platform_iam.json"  # 기본 시나리오 (git 관리)
IAM_EDIT_FILE = STORE_DIR / "iam.json"  # 시험 콘솔에서 고친 권한 (있으면 우선)
NOTE = "MOCK 데이터 (실제 정보 아님)"

# ---------- 신원 확인 · 권한 정보 · 결정 로그 ----------

DECISIONS: deque = deque(maxlen=1000)
_iam_cache: dict = {"key": None, "data": None}


def load_iam() -> dict:
    """파일이 바뀌면 다시 읽는다 (서버 재시작 없이 시나리오 변경). 콘솔에서 고친 권한이 있으면 그것을 쓴다."""
    path = IAM_EDIT_FILE if IAM_EDIT_FILE.exists() else IAM_FILE
    key = (path, path.stat().st_mtime)
    if _iam_cache["key"] != key:
        _iam_cache.update(key=key, data=json.loads(path.read_text(encoding="utf-8")))
    return _iam_cache["data"]


def verify_identity(token: str) -> dict:
    """에이전트 플랫폼이 서명한 신원 토큰 검증 (HS256). 실패하면 ValueError."""
    try:
        head, body, sig = token.split(".")
    except ValueError:
        raise ValueError("토큰 형식 오류")
    expected = base64.urlsafe_b64encode(
        hmac.new(SECRET.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
    if not hmac.compare_digest(sig, expected):
        raise ValueError("서명 불일치 (위조되었거나 비밀값이 다름)")
    claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    if claims.get("exp", 0) + 30 < time.time():
        raise ValueError("만료된 토큰")
    return claims


def record(service: str, endpoint: str, user: str | None, decision: str, policy: str, reason: str,
           claims: dict | None = None, **extra) -> None:
    """extra: 서비스별 부가 정보 (범용 테이블은 실행한 SQL·읽은 테이블·돌려준 행 수)."""
    DECISIONS.appendleft({"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "service": service, "endpoint": endpoint,
                          "user": user, "decision": decision, "policy": policy, "reason": reason,
                          "via_agent_id": (claims or {}).get("agent_id"),
                          "issuer": (claims or {}).get("iss"),  # agent-platform | dp-console(시험 콘솔)
                          "platform_department": (claims or {}).get("dept"), **extra})


class Caller:
    """데이터 플랫폼이 확인한 요청자. 부서·직책·등급·역할은 플랫폼이 보낸 값이 아니라 IAM 기준이다."""

    def __init__(self, username: str, info: dict, grants: list[dict], claims: dict, service: str, endpoint: str):
        self.username, self.info, self.grants, self.claims = username, info, grants, claims
        self.service, self.endpoint = service, endpoint

    @property
    def roles(self) -> set:
        return set(self.info.get("roles") or [])

    @property
    def full_access(self) -> bool:
        """보안 담당자(IAM 역할 security_officer): 모든 서비스에서 행·열·등급 제한 없이 전체 열람."""
        return FULL_ACCESS_ROLE in self.roles

    def allow(self, policy: str, reason: str, decision: str = "allow", **extra) -> dict:
        record(self.service, self.endpoint, self.username, decision, policy, reason, self.claims, **extra)
        return {"user": self.username, "decision": decision, "policy": policy, "reason": reason}

    def deny(self, policy: str, reason: str, status: int = 403, **extra):
        record(self.service, self.endpoint, self.username, "deny", policy, reason, self.claims, **extra)
        raise HTTPException(status, {"error": "access_denied", "policy": policy, "reason": reason, "user": self.username})


def caller(service: str):
    def dependency(request: Request, x_platform_identity: str | None = Header(None),
                   x_forwarded_user: str | None = Header(None)) -> Caller:
        endpoint = request.url.path
        claims: dict = {}
        if x_platform_identity:
            try:
                claims = verify_identity(x_platform_identity)
            except ValueError as e:
                record(service, endpoint, None, "deny", "AUTH-1", f"신원 토큰 검증 실패: {e}")
                raise HTTPException(401, {"error": "invalid_identity", "reason": f"신원 토큰 검증 실패: {e}"})
            username = claims.get("sub")
        elif TRUST_HEADERS and x_forwarded_user:
            username = x_forwarded_user  # 위조 가능 — 시연용 모드에서만
        else:
            record(service, endpoint, x_forwarded_user, "deny", "AUTH-1", "서명된 신원 토큰 없음")
            raise HTTPException(401, {"error": "identity_required",
                                      "reason": "서명된 신원 토큰(X-Platform-Identity)이 없습니다. "
                                                "X-Forwarded-User 같은 일반 헤더는 위조할 수 있어 권한 판단에 쓰지 않습니다."})
        iam = load_iam()
        info = iam["users"].get(username)
        c = Caller(username, info or {}, [g for g in iam.get("grants", []) if g["user"] == username], claims,
                   service, endpoint)
        if info is None:
            c.deny("AUTH-2", "데이터 플랫폼에 등록되지 않은 사용자입니다 (데이터 권한 신청 필요)")
        if info.get("status") != "active":
            c.deny("AUTH-3", f"데이터 권한이 정지된 사용자입니다 (상태: {info.get('status')})")
        return c

    return dependency


# ---------- ① 인사정보: 열(필드) 단위 권한 ----------

EMPLOYEES = [
    {"employee_id": "E1001", "name": "김에이", "department": "부서A", "title": "팀장", "extension": "1001",
     "phone": "010-0000-1001", "email": "kim.a@example.com", "hire_date": "2015-03-02", "salary": 82000000, "performance": "A"},
    {"employee_id": "E1002", "name": "이에이", "department": "부서A", "title": "사원", "extension": "1002",
     "phone": "010-0000-1002", "email": "lee.a@example.com", "hire_date": "2022-07-01", "salary": 46000000, "performance": "B"},
    {"employee_id": "E1003", "name": "정에이", "department": "부서A", "title": "사원", "extension": "1003",
     "phone": "010-0000-1003", "email": "jung.a@example.com", "hire_date": "2023-01-09", "salary": 44000000, "performance": "B+"},
    {"employee_id": "E2001", "name": "박비", "department": "부서B", "title": "대리", "extension": "2001",
     "phone": "010-0000-2001", "email": "park.b@example.com", "hire_date": "2019-04-15", "salary": 58000000, "performance": "A"},
    {"employee_id": "E2002", "name": "강비", "department": "부서B", "title": "팀장", "extension": "2002",
     "phone": "010-0000-2002", "email": "kang.b@example.com", "hire_date": "2012-09-03", "salary": 88000000, "performance": "A+"},
    {"employee_id": "E3001", "name": "최씨", "department": "부서C", "title": "사원", "extension": "3001",
     "phone": "010-0000-3001", "email": "choi.c@example.com", "hire_date": "2024-02-01", "salary": 42000000, "performance": "B"},
    {"employee_id": "E9001", "name": "관리자", "department": "플랫폼팀", "title": "매니저", "extension": "9001",
     "phone": "010-0000-9001", "email": "admin@example.com", "hire_date": "2016-05-20", "salary": 75000000, "performance": "A"},
]
DIRECTORY_FIELDS = ["employee_id", "name", "department", "title", "extension"]
CONTACT_FIELDS = DIRECTORY_FIELDS + ["phone", "email"]
ALL_FIELDS = CONTACT_FIELDS + ["hire_date", "salary", "performance"]


def hr_fields(c: Caller, emp: dict) -> tuple[list[str], str]:
    if emp["employee_id"] == c.info.get("employee_id"):
        return ALL_FIELDS, "HR-1 본인 정보"
    if "hr_officer" in c.roles:
        return ALL_FIELDS, "HR-2 인사 담당"
    if c.full_access:
        return ALL_FIELDS, "HR-5 보안 담당 (전체 열람)"
    if c.info.get("title") == "팀장" and emp["department"] == c.info.get("department"):
        return CONTACT_FIELDS, "HR-3 같은 부서 팀장 (연락처까지)"
    return DIRECTORY_FIELDS, "HR-4 사내 주소록 (기본 항목만)"


def hr_project(c: Caller, emp: dict) -> tuple[dict, str]:
    fields, policy = hr_fields(c, emp)
    return {**{f: emp[f] for f in fields}, "hidden_fields": [f for f in ALL_FIELDS if f not in fields]}, policy


hr = FastAPI(title="데이터 플랫폼 · 인사정보 (MOCK)", version="1.0",
             description="직원 인사정보 조회. 요청자에 따라 볼 수 있는 항목(급여·평가·연락처)이 달라진다.")
hr_caller = caller("hr")


@hr.get("/employees", operation_id="search_employees",
        summary="직원을 이름·부서로 검색한다. 권한에 따라 급여·평가·연락처 항목이 숨겨질 수 있다")
def search_employees(q: str | None = Query(None, description="이름 일부"),
                     department: str | None = Query(None, description="부서 이름"), c: Caller = Depends(hr_caller)):
    rows, policies = [], Counter()
    for e in EMPLOYEES:
        if (q and q not in e["name"]) or (department and department != e["department"]):
            continue
        row, policy = hr_project(c, e)
        rows.append(row)
        policies[policy] += 1
    hidden = any(r["hidden_fields"] for r in rows)
    access = c.allow(", ".join(f"{p} {n}건" for p, n in policies.items()) or "-",
                     "일부 항목은 권한이 없어 숨김" if hidden else "모든 항목 열람 가능", "filter" if hidden else "allow")
    return {"employees": rows, "_access": access, "note": NOTE}


@hr.get("/employees/{employee_id}", operation_id="get_employee", summary="직원 1명의 인사정보를 조회한다 (권한 밖 항목은 숨김)")
def get_employee(employee_id: str, c: Caller = Depends(hr_caller)):
    emp = next((e for e in EMPLOYEES if e["employee_id"] == employee_id), None)
    if emp is None:
        raise HTTPException(404, f"직원 {employee_id} 없음")
    row, policy = hr_project(c, emp)
    access = c.allow(policy, "일부 항목 숨김" if row["hidden_fields"] else "전체 항목", "filter" if row["hidden_fields"] else "allow")
    return {"employee": row, "_access": access, "note": NOTE}


@hr.get("/my-access", operation_id="my_hr_access", summary="내가 인사정보에서 볼 수 있는 범위를 확인한다")
def my_hr_access(c: Caller = Depends(hr_caller)):
    scope = ["본인 정보: 전체 항목"]
    if "hr_officer" in c.roles or c.full_access:
        scope.append("전 직원: 전체 항목 (" + ("인사 담당" if "hr_officer" in c.roles else "보안 담당") + ")")
    elif c.info.get("title") == "팀장":
        scope.append(f"{c.info['department']} 직원: 연락처까지 (급여·평가 제외)")
    scope.append("그 외 직원: 이름·부서·직책·내선번호")
    return {"user": c.username, "department": c.info.get("department"), "title": c.info.get("title"),
            "roles": sorted(c.roles), "scope": scope, "_access": c.allow("HR-0", "권한 범위 조회")}


# ---------- ② 영업 실적: 행 단위 권한 ----------

DEALS = [
    {"deal_id": "D-101", "quarter": "2026-Q3", "department": "부서A", "owner": "E1001", "customer": "한빛물산", "stage": "계약", "amount": 120000000},
    {"deal_id": "D-102", "quarter": "2026-Q3", "department": "부서A", "owner": "E1002", "customer": "누리테크", "stage": "제안", "amount": 45000000},
    {"deal_id": "D-103", "quarter": "2026-Q3", "department": "부서A", "owner": "E1003", "customer": "동해유통", "stage": "협상", "amount": 78000000},
    {"deal_id": "D-104", "quarter": "2026-Q4", "department": "부서A", "owner": "E1002", "customer": "서울바이오", "stage": "발굴", "amount": 30000000},
    {"deal_id": "D-201", "quarter": "2026-Q3", "department": "부서B", "owner": "E2002", "customer": "가람건설", "stage": "계약", "amount": 210000000},
    {"deal_id": "D-202", "quarter": "2026-Q3", "department": "부서B", "owner": "E2001", "customer": "미래정밀", "stage": "제안", "amount": 64000000},
    {"deal_id": "D-203", "quarter": "2026-Q4", "department": "부서B", "owner": "E2002", "customer": "청솔에너지", "stage": "협상", "amount": 95000000},
]

sales = FastAPI(title="데이터 플랫폼 · 영업 실적 (MOCK)", version="1.0",
                description="영업 건(딜) 조회. 담당자·부서에 따라 볼 수 있는 행이 다르고, 부서별 합계는 누구나 볼 수 있다.")
sales_caller = caller("sales")


def sales_scope(c: Caller) -> tuple[str, str] | None:
    if c.roles & {"finance", "executive"}:
        return "all", "SALES-3 전사 (재무·경영진)"
    if c.full_access:
        return "all", "SALES-5 전사 (보안 담당)"
    if "sales_manager" in c.roles:
        return "department", f"SALES-1 부서 전체 ({c.info.get('department')})"
    if "sales_staff" in c.roles:
        return "own", "SALES-2 본인 담당 건만"
    return None


@sales.get("/deals", operation_id="list_deals", summary="영업 건(딜) 상세 목록을 조회한다. 권한에 따라 보이는 행이 다르다")
def list_deals(quarter: str | None = Query(None, description="예: 2026-Q3 (생략 시 전체)"), c: Caller = Depends(sales_caller)):
    scope = sales_scope(c)
    if scope is None:
        c.deny("SALES-0", "영업 상세 데이터 권한이 없습니다 (부서별 합계는 get_sales_summary 로 조회 가능)")
    kind, policy = scope
    rows = [d for d in DEALS if (not quarter or d["quarter"] == quarter) and (
        kind == "all" or (kind == "department" and d["department"] == c.info.get("department"))
        or (kind == "own" and d["owner"] == c.info.get("employee_id")))]
    total = sum(1 for d in DEALS if not quarter or d["quarter"] == quarter)
    access = c.allow(policy, f"전체 {total}건 중 {len(rows)}건 표시", "allow" if len(rows) == total else "filter")
    return {"deals": rows, "_access": access, "note": NOTE}


@sales.get("/summary", operation_id="get_sales_summary", summary="부서·분기별 영업 금액 합계를 조회한다 (모든 등록 사용자)")
def get_sales_summary(quarter: str | None = Query(None, description="예: 2026-Q3"), c: Caller = Depends(sales_caller)):
    totals: dict = {}
    for d in DEALS:
        if quarter and d["quarter"] != quarter:
            continue
        key = (d["department"], d["quarter"])
        t = totals.setdefault(key, {"department": d["department"], "quarter": d["quarter"], "deals": 0, "amount": 0})
        t["deals"] += 1
        t["amount"] += d["amount"]
    return {"summary": list(totals.values()), "_access": c.allow("SALES-4 집계 공개", "개별 건 없이 합계만"), "note": NOTE}


@sales.get("/my-access", operation_id="my_sales_access", summary="내가 영업 데이터에서 볼 수 있는 범위를 확인한다")
def my_sales_access(c: Caller = Depends(sales_caller)):
    scope = sales_scope(c)
    return {"user": c.username, "roles": sorted(c.roles), "deals": scope[1] if scope else "상세 조회 불가 (SALES-0)",
            "summary": "부서별 합계 조회 가능 (SALES-4)", "_access": c.allow("SALES-0", "권한 범위 조회")}


# ---------- ③ 문서: 컬렉션 · 보안 등급 + 부서 한정 (저장·색인은 dp_docstore) ----------

LEVELS = {"public": 0, "internal": 1, "confidential": 2, "secret": 3}
LEVEL_LABELS = {"public": "공개", "internal": "사내", "confidential": "대외비", "secret": "극비"}
STORE = DocStore()
documents = FastAPI(title="데이터 플랫폼 · 문서 (MOCK)", version="2.0",
                    description="사내 문서를 컬렉션별로 검색·열람한다. 보안 등급과 부서 한정 여부에 따라 보이는 문서가 다르다. "
                                "문서 올리기는 데이터 플랫폼 포털(/portal)에서 한다.")
docs_caller = caller("documents")


def doc_check(info: dict, doc: dict) -> tuple[bool, str, str]:
    if FULL_ACCESS_ROLE in (info.get("roles") or []):
        return True, "DOC-3 보안 담당", "전체 열람 (등급·부서 한정 없음)"
    clearance = info.get("clearance", "public")
    if LEVELS[clearance] < LEVELS.get(doc["classification"], LEVELS["secret"]):
        return False, "DOC-1 보안 등급", (f"문서 등급 '{LEVEL_LABELS.get(doc['classification'], doc['classification'])}'이 "
                                          f"열람 등급 '{LEVEL_LABELS[clearance]}'보다 높습니다")
    if doc["departments"] and info.get("department") not in doc["departments"]:
        return False, "DOC-2 부서 한정", f"{', '.join(doc['departments'])} 한정 문서입니다"
    return True, "DOC-1·2 통과", "열람 가능"


def can_upload(info: dict, col: dict, classification: str | None = None) -> tuple[bool, str, str]:
    """올리기 규칙: 회사 공용 컬렉션은 문서 관리자만, 부서 컬렉션은 그 부서 구성원만, 내 열람 등급보다 높은 등급 금지."""
    if "doc_admin" not in (info.get("roles") or []):
        if not col["owner_department"]:
            return False, "DOC-U1 회사 공용 컬렉션", "회사 공용 컬렉션은 문서 관리자만 올릴 수 있습니다"
        if info.get("department") != col["owner_department"]:
            return False, "DOC-U2 부서 컬렉션", f"{col['owner_department']} 구성원만 올릴 수 있습니다"
    if classification and LEVELS.get(classification, 99) > LEVELS[info.get("clearance", "public")]:
        return False, "DOC-U3 등급 상한", "내 열람 등급보다 높은 등급으로는 올릴 수 없습니다"
    return True, "DOC-U 통과", "올리기 가능"


def parse_collections(text: str | None) -> list[str] | None:
    if not text:
        return None
    ids = [x.strip() for x in text.split(",") if x.strip()]
    unknown = [x for x in ids if x not in STORE.collections]
    if unknown:
        raise HTTPException(404, f"없는 컬렉션: {', '.join(unknown)} (list_collections 로 확인)")
    return ids


def visible_docs(info: dict, collections: list[str] | None) -> tuple[list[dict], list[dict]]:
    pool = [d for d in STORE.docs.values() if not collections or d["collection"] in collections]
    ok = [d for d in pool if doc_check(info, d)[0]]
    return ok, [d for d in pool if d not in ok]


def doc_meta(d: dict) -> dict:
    return {k: d[k] for k in ("doc_id", "title", "collection", "classification", "departments", "uploaded_by",
                              "uploaded_at", "source")}


@documents.get("/collections", operation_id="list_collections", summary="문서 컬렉션 목록과 컬렉션별로 내가 볼 수 있는 문서 수")
def list_collections(c: Caller = Depends(docs_caller)):
    rows = [{**{k: col[k] for k in ("id", "name", "description", "owner_department")},
             "documents": len(visible_docs(c.info, [col["id"]])[0]), "can_upload": can_upload(c.info, col)[0]}
            for col in STORE.collections.values()]
    return {"collections": rows, "_access": c.allow("DOC-0", "컬렉션 목록 조회"), "note": NOTE}


@documents.get("/search", operation_id="search_documents",
               summary="문서를 검색한다. q 가 있으면 질문과 관련된 본문 조각(passages)을 점수순으로 돌려준다. 권한 밖 문서는 나오지 않는다")
def search_documents(q: str | None = Query(None, description="질문이나 키워드 (생략 시 문서 목록만)"),
                     collections: str | None = Query(None, description="컬렉션 ID, 쉼표로 여러 개 (생략 시 전체)"),
                     limit: int = Query(5, ge=1, le=10, description="본문 조각 최대 개수"),
                     c: Caller = Depends(docs_caller)):
    cols = parse_collections(collections)
    visible, hidden = visible_docs(c.info, cols)
    if q:
        passages = STORE.search(q, visible, limit)
        docs = [doc_meta(STORE.docs[i]) for i in dict.fromkeys(p["doc_id"] for p in passages)]
        hidden_count = sum(1 for d in hidden if STORE.search(q, [d], 1))
    else:
        passages, docs, hidden_count = [], [doc_meta(d) for d in visible], len(hidden)
    access = c.allow("DOC-1·2", f"권한 밖 문서 {hidden_count}건 제외", "filter" if hidden_count else "allow")
    return {"documents": docs, "passages": passages, "hidden_count": hidden_count, "_access": access,
            "note": NOTE + " · hidden_count 는 시험용 정보 (실제 시스템은 숨긴 건수도 알려주지 않는 것이 일반적)"}


@documents.get("/read/{doc_id}", operation_id="read_document",
               summary="문서 1건의 본문을 읽는다 (권한이 없으면 거부). 긴 문서는 앞부분만 오므로 search_documents 로 필요한 조각을 찾는다")
def read_document(doc_id: str, c: Caller = Depends(docs_caller)):
    doc = STORE.docs.get(doc_id)
    if doc is None:
        raise HTTPException(404, f"문서 {doc_id} 없음")
    ok, policy, reason = doc_check(c.info, doc)
    if not ok:
        c.deny(policy, reason)
    return {"document": {**doc_meta(doc), "content": doc["text"][:6000]}, "truncated": len(doc["text"]) > 6000,
            "_access": c.allow(policy, reason), "note": NOTE}


@documents.get("/my-access", operation_id="my_document_access", summary="내 문서 열람 등급·부서와 올릴 수 있는 컬렉션을 확인한다")
def my_document_access(c: Caller = Depends(docs_caller)):
    clearance = c.info.get("clearance", "public")
    return {"user": c.username, "clearance": LEVEL_LABELS[clearance], "department": c.info.get("department"),
            "rule": ("보안 담당: 등급·부서 한정 없이 모든 문서 열람 (DOC-3)" if c.full_access else
                     "문서 등급이 내 열람 등급 이하이고, 부서 한정 문서는 내 부서가 포함되어야 열람 가능"),
            "can_upload": [col["id"] for col in STORE.collections.values() if can_upload(c.info, col)[0]],
            "_access": c.allow("DOC-0", "권한 범위 조회")}


# ---------- ④ 고객 정보: 목적·기간 한정 승인 + 마스킹 + 건수 제한 ----------

CUSTOMERS = [
    {"customer_id": "C-001", "name": "홍길동", "grade": "VIP", "region": "서울", "phone": "010-5555-0001", "email": "hong@example.com", "last_contact": "2026-10-12", "voc": "출동 지연 불만"},
    {"customer_id": "C-002", "name": "김영희", "grade": "일반", "region": "경기", "phone": "010-5555-0002", "email": "younghee@example.com", "last_contact": "2026-10-20", "voc": "요금 문의"},
    {"customer_id": "C-003", "name": "이철수", "grade": "VIP", "region": "부산", "phone": "010-5555-0003", "email": "chulsoo@example.com", "last_contact": "2026-09-30", "voc": "CCTV 추가 설치 요청"},
    {"customer_id": "C-004", "name": "박민수", "grade": "일반", "region": "서울", "phone": "010-5555-0004", "email": "minsu@example.com", "last_contact": "2026-10-28", "voc": "앱 로그인 오류"},
    {"customer_id": "C-005", "name": "최지은", "grade": "골드", "region": "대전", "phone": "010-5555-0005", "email": "jieun@example.com", "last_contact": "2026-10-02", "voc": "해지 문의"},
    {"customer_id": "C-006", "name": "정우성", "grade": "일반", "region": "서울", "phone": "010-5555-0006", "email": "woosung@example.com", "last_contact": "2026-10-15", "voc": "출입카드 재발급"},
    {"customer_id": "C-007", "name": "강하늘", "grade": "골드", "region": "광주", "phone": "010-5555-0007", "email": "haneul@example.com", "last_contact": "2026-10-25", "voc": "감지기 오작동"},
]
MAX_ROWS = 5
customers = FastAPI(title="데이터 플랫폼 · 고객 정보 (MOCK)", version="1.0",
                    description="고객 정보 조회. 목적·기간이 정해진 접근 승인이 있어야 하고, 개인정보 승인이 없으면 연락처가 마스킹된다.")
customers_caller = caller("customers")


def customer_grant(c: Caller) -> dict:
    if c.full_access:  # 승인 신청 없이, 개인정보까지 (CUS-4). 한 번에 5건 제한(CUS-3)은 똑같이 적용
        return {"purpose": "보안 점검 (CUS-4 보안 담당)", "expires": "기한 없음", "pii": True}
    grants = [g for g in c.grants if g["dataset"] == "customers"]
    if not grants:
        c.deny("CUS-1 접근 승인", "고객 정보 접근 승인이 없습니다. 데이터 포털에서 사용 목적을 적어 신청하세요")
    valid = [g for g in grants if date.fromisoformat(g["expires"]) >= date.today()]
    if not valid:
        latest = max(g["expires"] for g in grants)
        c.deny("CUS-1 접근 승인", f"고객 정보 접근 승인이 {latest}에 만료되었습니다. 다시 신청하세요")
    return valid[0]


def mask(row: dict) -> dict:
    local, _, domain = row["email"].partition("@")
    return {**row, "name": row["name"][0] + "*" * (len(row["name"]) - 2) + row["name"][-1],
            "phone": row["phone"][:4] + "****" + row["phone"][-5:], "email": local[0] + "***@" + domain}


def customer_view(grant: dict, row: dict) -> dict:
    return row if grant.get("pii") else mask(row)


@customers.get("/search", operation_id="search_customers",
               summary="고객을 지역·등급·키워드로 검색한다 (접근 승인 필요, 한 번에 최대 5건)")
def search_customers(q: str | None = Query(None, description="이름·VOC 키워드"), region: str | None = Query(None),
                     grade: str | None = Query(None, description="VIP | 골드 | 일반"),
                     limit: int = Query(5, ge=1, le=50, description="최대 건수 (5건 초과 요청은 5건으로 제한)"),
                     c: Caller = Depends(customers_caller)):
    grant = customer_grant(c)
    hits = [r for r in CUSTOMERS if (not q or q in r["name"] or q in r["voc"]) and (not region or r["region"] == region)
            and (not grade or r["grade"] == grade)]
    shown = hits[:min(limit, MAX_ROWS)]
    notes = [f"승인 목적: {grant['purpose']} (~{grant['expires']})",
             "개인정보 표시" if grant.get("pii") else "CUS-2 개인정보 마스킹"]
    if len(hits) > len(shown):
        notes.append(f"CUS-3 조회 건수 제한: {len(hits)}건 중 {len(shown)}건만 표시")
    access = c.allow("CUS-1·2·3", " / ".join(notes),
                     "allow" if grant.get("pii") and len(hits) == len(shown) else "filter")
    return {"customers": [customer_view(grant, r) for r in shown], "total_matched": len(hits), "_access": access,
            "note": NOTE}


@customers.get("/records/{customer_id}", operation_id="get_customer", summary="고객 1명의 정보를 조회한다 (접근 승인 필요)")
def get_customer(customer_id: str, c: Caller = Depends(customers_caller)):
    grant = customer_grant(c)
    row = next((r for r in CUSTOMERS if r["customer_id"] == customer_id), None)
    if row is None:
        raise HTTPException(404, f"고객 {customer_id} 없음")
    access = c.allow("CUS-1·2", "개인정보 표시" if grant.get("pii") else "개인정보 마스킹",
                     "allow" if grant.get("pii") else "filter")
    return {"customer": customer_view(grant, row), "_access": access, "note": NOTE}


@customers.get("/my-access", operation_id="my_customer_access", summary="내 고객 정보 접근 승인 상태를 확인한다")
def my_customer_access(c: Caller = Depends(customers_caller)):
    grants = [g for g in c.grants if g["dataset"] == "customers"]
    return {"user": c.username,
            "full_access": "보안 담당: 승인 없이 개인정보까지 조회 (CUS-4), 한 번에 최대 5건" if c.full_access else None,
            "grants": [{**g, "valid": date.fromisoformat(g["expires"]) >= date.today()} for g in grants] or "없음",
            "rule": "유효한 승인이 있어야 조회 가능, 개인정보(pii) 승인이 없으면 이름·연락처 마스킹, 한 번에 최대 5건",
            "_access": c.allow("CUS-0", "권한 범위 조회")}


# ---------- ⑤ 범용 테이블: 읽기 전용 SQL + 테이블·컬럼·행 권한 (저장·권한 적용은 dp_tables) ----------

TABLES = TableStore()
UNRESTRICTED = ("제한 없음", "전체 열람 (행·컬럼 제한 없음)")
tables = FastAPI(title="데이터 플랫폼 · 테이블 (MOCK)", version="1.0",
                 description="테이블을 읽기 전용 SQL(SELECT)로 조회한다. 요청자에 따라 볼 수 있는 테이블·행·컬럼이 다르다.")
tables_caller = caller("tables")


@tables.get("/tables", operation_id="list_tables",
            summary="내가 조회할 수 있는 테이블 목록과 컬럼(이름·형식·설명), 나에게 적용되는 제한을 본다. SQL 을 쓰기 전에 먼저 부른다")
def list_tables(c: Caller = Depends(tables_caller)):
    visible = TABLES.visible(c.username, c.info)
    total = len(TABLES.catalog())
    access = c.allow("TBL-1 테이블 권한", f"테이블 {total}개 중 {len(visible)}개 조회 가능",
                     "allow" if len(visible) == total else "filter")
    return {"tables": visible, "_access": access, "note": NOTE}


@tables.get("/tables/{table}", operation_id="describe_table",
            summary="테이블 1개의 컬럼과 예시 행 3건을 본다 (나에게 보이는 범위 그대로)")
def describe_table(table: str, c: Caller = Depends(tables_caller)):
    try:
        info = TABLES.describe(table, c.username, c.info)
    except QueryDenied as e:
        c.deny(e.policy, e.reason, tables=[table])
    except TableError as e:
        raise HTTPException(e.status, str(e))
    access = c.allow("TBL-1·2·3", info["restrictions"], "allow" if info["restrictions"] in UNRESTRICTED else "filter",
                     tables=[info["table"]])
    return {**info, "_access": access, "note": NOTE}


@tables.get("/query", operation_id="run_sql",
            summary="읽기 전용 SQL(SELECT) 1문장을 실행한다 (SQLite 문법). 테이블·컬럼 이름은 list_tables 로 먼저 확인한다. "
                    "요청자 권한에 따라 행이 걸러지거나 컬럼이 숨김·마스킹된 상태로 조회되며, INSERT·UPDATE·DELETE 는 거부된다")
def run_sql(sql: str = Query(..., description="SELECT 문 1개. 예: SELECT category, count(*) AS n FROM voc_tickets GROUP BY category"),
            max_rows: int = Query(100, ge=1, le=500, description="돌려받을 최대 행 수"),
            c: Caller = Depends(tables_caller)):
    try:
        result = TABLES.query(sql, c.username, c.info, max_rows)
    except QueryDenied as e:
        c.deny(e.policy, e.reason, sql=sql)
    except TableError as e:
        record("tables", c.endpoint, c.username, "error", "SQL-2 실행 오류", str(e), c.claims, sql=sql)
        raise HTTPException(e.status, str(e))
    limited = [t for t in result["tables"] if t["restrictions"] not in UNRESTRICTED]
    reason = "; ".join(f"{t['table']}: {t['restrictions']}" for t in result["tables"]) or "테이블 없이 계산만"
    access = c.allow("TBL-1·2·3", reason, "filter" if limited else "allow", sql=sql,
                     tables=[t["table"] for t in result["tables"]], rows=result["row_count"])
    return {**result, "_access": access, "note": NOTE}


@tables.get("/my-access", operation_id="my_table_access", summary="내가 테이블 데이터에서 볼 수 있는 범위를 확인한다")
def my_table_access(c: Caller = Depends(tables_caller)):
    visible = {t["table"]: t["restrictions"] for t in TABLES.visible(c.username, c.info)}
    return {"user": c.username, "department": c.info.get("department"), "roles": sorted(c.roles),
            "tables": visible, "denied_tables": [m["name"] for m in TABLES.catalog() if m["name"] not in visible],
            "rule": "테이블마다 조회 허용 대상, 행 필터(내 부서·본인 행만), 컬럼 숨김·마스킹이 정해져 있다",
            "_access": c.allow("TBL-0", "권한 범위 조회")}


# ---------- 루트: 안내 · 결정 로그 ----------

app = FastAPI(title="MOCK 데이터 플랫폼", version="1.0",
              description="서비스별 OpenAPI 명세: /hr/openapi.json, /sales/openapi.json, /documents/openapi.json, "
                          "/customers/openapi.json, /tables/openapi.json. 접근 판단 기록: /audit/decisions")
# 에이전트 플랫폼 포털(브라우저)의 '데이터 플랫폼 (MOCK)' 화면이 이 서버를 직접 부른다 (플랫폼 백엔드는 중계하지 않음)
app.add_middleware(CORSMiddleware, allow_methods=["*"], allow_headers=["*"], expose_headers=["Content-Disposition"],
                   allow_origins=[o.strip() for o in os.getenv(
                       "MOCK_DP_CORS_ORIGINS", "http://127.0.0.1:8000,http://localhost:8000,"
                                               "http://127.0.0.1:5173,http://localhost:5173").split(",") if o.strip()])
SERVICES = {"hr": hr, "sales": sales, "documents": documents, "customers": customers, "tables": tables}
for _name, _sub in SERVICES.items():
    app.mount(f"/{_name}", _sub)


@app.get("/", summary="서비스 목록과 권한 시나리오")
def index():
    iam = load_iam()
    return {"services": {n: {"title": s.title, "openapi": f"/{n}/openapi.json"} for n, s in SERVICES.items()},
            "identity": "X-Platform-Identity (JWT HS256, MOCK_DP_IDENTITY_SECRET)" +
                        (" · X-Forwarded-User 도 신뢰(시연 모드)" if TRUST_HEADERS else ""),
            "users": {u: {k: v for k, v in i.items() if not k.startswith("_")} | {"scenario": i.get("_시나리오")}
                      for u, i in iam["users"].items()},
            "grants": iam.get("grants", [])}


# ---------- 문서 포털: 사람이 데이터 플랫폼에 직접 문서를 올린다 (에이전트 플랫폼과 무관) ----------

def portal_user(request: Request, x_dp_user: str | None = Header(None)) -> tuple[str, dict]:
    """데이터 플랫폼 자체 로그인 (MOCK: 아이디만으로 식별)."""
    info = load_iam()["users"].get(x_dp_user or "")
    if info is None:
        record("portal", request.url.path, x_dp_user, "deny", "AUTH-2", "포털 로그인 필요 또는 미등록 사용자")
        raise HTTPException(401, "데이터 플랫폼 포털에 로그인하세요 (X-DP-User)")
    if info.get("status") != "active":
        record("portal", request.url.path, x_dp_user, "deny", "AUTH-3", "권한 정지 사용자")
        raise HTTPException(403, "데이터 권한이 정지된 사용자입니다")
    return x_dp_user, info


@app.get("/portal", response_class=HTMLResponse, summary="문서 포털 화면 (MOCK)")
def portal_page():
    return PORTAL_HTML


@app.get("/portal/api/me", summary="포털: 내 정보, 컬렉션별 올리기 가능 여부, 내가 볼 수 있는 문서")
def portal_me(who: tuple = Depends(portal_user)):
    username, info = who
    is_admin = "doc_admin" in (info.get("roles") or [])
    cols = [{**{k: col[k] for k in ("id", "name", "description", "owner_department")},
             "can_upload": (r := can_upload(info, col))[0], "upload_rule": r[2]} for col in STORE.collections.values()]
    docs = [{**doc_meta(d), "can_delete": d["source"] == "upload" and (is_admin or d["uploaded_by"] == username)}
            for d in visible_docs(info, None)[0]]
    return {"user": username, "info": {k: v for k, v in info.items() if not k.startswith("_")},
            "levels": [k for k, v in LEVELS.items() if v <= LEVELS[info.get("clearance", "public")]],
            "collections": cols, "documents": docs, "allowed_ext": sorted(ALLOWED_EXT)}


@app.post("/portal/api/upload", summary="포털: 문서 올리기 (회사 공용 컬렉션은 문서 관리자만, 부서 컬렉션은 그 부서만, 내 등급 이하)")
async def portal_upload(collection: str = Form(...), title: str = Form(...), classification: str = Form(...),
                        departments: str = Form("", description="부서 한정 (쉼표, 비우면 등급만 적용)"),
                        file: UploadFile = File(...), who: tuple = Depends(portal_user)):
    username, info = who
    col = STORE.collections.get(collection)
    if col is None:
        raise HTTPException(404, f"없는 컬렉션: {collection}")
    if classification not in LEVELS:
        raise HTTPException(422, f"등급은 {', '.join(LEVELS)} 중 하나")
    ok, policy, reason = can_upload(info, col, classification)
    if not ok:
        record("portal", "/portal/api/upload", username, "deny", policy, reason)
        raise HTTPException(403, {"error": "upload_denied", "policy": policy, "reason": reason})
    try:
        doc = STORE.add_upload(collection=collection, title=title.strip() or file.filename, classification=classification,
                               departments=[d.strip() for d in departments.split(",") if d.strip()] or None,
                               uploaded_by=username, filename=file.filename or "upload.txt", data=await file.read())
    except ValueError as e:
        raise HTTPException(422, str(e))
    record("portal", "/portal/api/upload", username, "allow", policy, f"{doc['doc_id']} 올림 ({collection})")
    return {"document": doc_meta(doc), "chunks": len(doc["chunks"]), "characters": len(doc["text"])}


@app.delete("/portal/api/docs/{doc_id}", summary="포털: 문서 삭제 (올린 사람 또는 문서 관리자, 기본 문서는 불가)")
def portal_delete(doc_id: str, who: tuple = Depends(portal_user)):
    username, info = who
    doc = STORE.docs.get(doc_id)
    if doc is None:
        raise HTTPException(404, f"문서 {doc_id} 없음")
    if doc["source"] != "upload":
        raise HTTPException(403, "기본(seed) 문서는 포털에서 삭제할 수 없습니다")
    if doc["uploaded_by"] != username and "doc_admin" not in (info.get("roles") or []):
        record("portal", f"/portal/api/docs/{doc_id}", username, "deny", "DOC-D1", "올린 사람·문서 관리자만 삭제")
        raise HTTPException(403, "올린 사람 또는 문서 관리자만 삭제할 수 있습니다")
    STORE.delete(doc_id)
    record("portal", f"/portal/api/docs/{doc_id}", username, "allow", "DOC-D1", "삭제")
    return {"deleted": doc_id}


PORTAL_HTML = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>데이터 플랫폼 문서 포털 (MOCK)</title>
<style>
 body{font-family:system-ui,'Malgun Gothic',sans-serif;margin:0;background:#f6f7f9;color:#1d2330}
 header{background:#1f3a5f;color:#fff;padding:14px 20px} header small{opacity:.8}
 main{max-width:1000px;margin:0 auto;padding:16px}
 section{background:#fff;border:1px solid #dde1e7;border-radius:8px;padding:14px 16px;margin-bottom:14px}
 h2{font-size:16px;margin:0 0 10px} table{width:100%;border-collapse:collapse;font-size:13px}
 th,td{border-bottom:1px solid #eceff3;padding:6px 4px;text-align:left;vertical-align:top}
 label{display:block;font-size:13px;margin:8px 0 3px} input,select{padding:6px;font-size:13px;width:100%;box-sizing:border-box}
 button{padding:7px 14px;border:0;border-radius:6px;background:#1f3a5f;color:#fff;cursor:pointer} button.del{background:#b23b3b;padding:3px 8px}
 .row{display:grid;grid-template-columns:1fr 1fr;gap:10px} .msg{margin-top:8px;font-size:13px} .no{color:#999} .err{color:#b23b3b}
</style></head><body>
<header><b>데이터 플랫폼 문서 포털</b> <small>MOCK · 에이전트는 여기 올린 문서를 데이터 플랫폼 API 로 검색합니다</small></header>
<main>
<section><h2>로그인 (MOCK: 데이터 플랫폼 사용자 선택)</h2>
 <select id="user"></select><div id="me" class="msg"></div></section>
<section><h2>컬렉션</h2><table id="cols"></table></section>
<section><h2>문서 올리기</h2>
 <div class="row"><div><label>컬렉션</label><select id="col"></select></div><div><label>제목</label><input id="title"></div></div>
 <div class="row"><div><label>보안 등급 (내 등급 이하만)</label><select id="cls"></select></div>
  <div><label>부서 한정 (쉼표, 비우면 등급만 적용)</label><input id="depts"></div></div>
 <label>파일 (txt, md, pdf, docx · 최대 5MB)</label><input type="file" id="file">
 <p><button onclick="upload()">올리기</button></p><div id="upmsg" class="msg"></div></section>
<section><h2>내가 볼 수 있는 문서</h2><table id="docs"></table></section>
</main>
<script>
const LV={public:"공개",internal:"사내",confidential:"대외비",secret:"극비"};
const $=id=>document.getElementById(id); let me=null;
const H=()=>({"X-DP-User":$("user").value});
async function init(){const r=await (await fetch("/")).json(); const users=Object.keys(r.users);
 $("user").innerHTML=users.map(u=>`<option value="${u}">${u} — ${r.users[u].name} (${r.users[u].department}, ${r.users[u].status})</option>`).join("");
 try{const saved=localStorage.getItem("dpUser"); if(saved&&users.includes(saved)) $("user").value=saved;}catch(e){}
 $("user").onchange=()=>{try{localStorage.setItem("dpUser",$("user").value)}catch(e){} load();}; load();}
async function load(){const r=await fetch("/portal/api/me",{headers:H()}); const j=await r.json();
 if(!r.ok){me=null;$("me").innerHTML=`<span class="err">${j.detail}</span>`;["cols","docs"].forEach(i=>$(i).innerHTML="");$("col").innerHTML="";return;}
 me=j; const i=j.info; $("me").textContent=`${i.name} · ${i.department} · ${i.title} · 열람 등급 ${LV[i.clearance]} · 역할 ${(i.roles||[]).join(", ")||"없음"}`;
 $("cols").innerHTML="<tr><th>ID</th><th>이름</th><th>설명</th><th>올리기</th></tr>"+j.collections.map(c=>`<tr><td>${c.id}</td><td>${c.name}</td><td>${c.description}</td><td>${c.can_upload?"✅":`<span class=no>${c.upload_rule}</span>`}</td></tr>`).join("");
 $("col").innerHTML=j.collections.filter(c=>c.can_upload).map(c=>`<option value="${c.id}" data-dept="${c.owner_department||""}">${c.name}</option>`).join("")||"<option value=''>(올릴 수 있는 컬렉션 없음)</option>";
 $("cls").innerHTML=j.levels.map(l=>`<option value="${l}" ${l=="internal"?"selected":""}>${LV[l]}</option>`).join("");
 const pick=()=>{const o=$("col").selectedOptions[0]; $("depts").value=o?o.dataset.dept||"":"";}; $("col").onchange=pick; pick();
 $("docs").innerHTML="<tr><th>ID</th><th>제목</th><th>컬렉션</th><th>등급</th><th>부서 한정</th><th>올린 사람</th><th></th></tr>"+j.documents.map(d=>`<tr><td>${d.doc_id}</td><td>${d.title}</td><td>${d.collection}</td><td>${LV[d.classification]||d.classification}</td><td>${(d.departments||[]).join(", ")}</td><td>${d.uploaded_by||"(기본)"}</td><td>${d.can_delete?`<button class=del onclick="del('${d.doc_id}')">삭제</button>`:""}</td></tr>`).join("");}
async function upload(){const f=$("file").files[0]; if(!f||!$("col").value){$("upmsg").innerHTML="<span class=err>컬렉션과 파일을 고르세요</span>";return;}
 const fd=new FormData(); fd.append("collection",$("col").value); fd.append("title",$("title").value||f.name); fd.append("classification",$("cls").value); fd.append("departments",$("depts").value); fd.append("file",f);
 const r=await fetch("/portal/api/upload",{method:"POST",headers:H(),body:fd}); const j=await r.json();
 $("upmsg").innerHTML=r.ok?`✅ ${j.document.doc_id} 올림 (본문 ${j.characters}자, 조각 ${j.chunks}개)`:`<span class=err>${typeof j.detail=="object"?j.detail.reason:j.detail}</span>`; if(r.ok){$("file").value="";$("title").value="";load();}}
async function del(id){if(!confirm(id+" 삭제?"))return; const r=await fetch("/portal/api/docs/"+id,{method:"DELETE",headers:H()}); if(!r.ok)alert((await r.json()).detail); load();}
init();
</script></body></html>"""


@app.get("/audit/decisions", summary="데이터 플랫폼의 접근 판단 기록 (최신순, 메모리 보관 1000건)")
def decisions(user: str | None = None, service: str | None = None, decision: str | None = None,
              limit: int = Query(50, ge=1, le=1000)):
    rows = [d for d in DECISIONS if (not user or d["user"] == user) and (not service or d["service"] == service)
            and (not decision or d["decision"] == decision)]
    return rows[:limit]


# ---------- 시험 콘솔 (MOCK 전용) ----------

def sign_console(username: str, service: str, ttl: int = 60) -> str:
    """콘솔이 고른 사용자 신원으로 서명 토큰을 만든다 (에이전트 플랫폼 서명과 같은 형식, 발급자만 dp-console)."""
    def enc(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj, ensure_ascii=False).encode()).rstrip(b"=").decode()
    now = int(time.time())
    head = enc({"alg": "HS256", "typ": "JWT"})
    body = enc({"iss": "dp-console", "sub": username, "aud": service, "iat": now, "exp": now + ttl})
    sig = base64.urlsafe_b64encode(hmac.new(SECRET.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sig.rstrip(b'=').decode()}"


@app.get("/console/catalog", tags=["console"], summary="시험 콘솔: 서비스별 조회 API 와 입력 항목")
def console_catalog():
    result = []
    for name, sub in SERVICES.items():
        for path, item in sub.openapi()["paths"].items():
            op = item.get("get")
            if op:
                result.append({"service": name, "operation_id": op.get("operationId"), "path": path,
                               "summary": op.get("summary", ""),
                               "params": [{"name": p["name"], "in": p["in"], "required": p.get("required", False),
                                           "description": p.get("description") or p.get("schema", {}).get("description", "")}
                                          for p in op.get("parameters", [])]})
    return result


@app.post("/console/call", tags=["console"],
          summary="시험 콘솔: 고른 사용자 신원으로 서비스를 실제로 호출 (권한 판단·결정 로그는 에이전트 경유와 같음)")
def console_call(user: str = Body(..., description="데이터 플랫폼 사용자. 빈 값이면 신원 없이 호출(401 시험)"),
                 service: str = Body(...), path: str = Body(..., description="예: /employees/E1002"),
                 params: dict = Body(default={})):
    if service not in SERVICES or not path.startswith("/") or ".." in path:
        raise HTTPException(400, "서비스 또는 경로가 올바르지 않습니다")
    headers = {"X-Platform-Identity": sign_console(user, service)} if user else {}
    started = time.monotonic()
    r = httpx.get(f"http://127.0.0.1:{PORT}/{service}{path}", params={k: v for k, v in params.items() if v not in ("", None)},
                  headers=headers, timeout=15)
    try:
        body = r.json()
    except ValueError:
        body = r.text
    return {"status": r.status_code, "body": body, "elapsed_ms": int((time.monotonic() - started) * 1000)}


@app.get("/console/iam", tags=["console"], summary="시험 콘솔: 지금 적용 중인 권한(IAM)")
def console_iam():
    return {**load_iam(), "edited": IAM_EDIT_FILE.exists()}


@app.put("/console/iam", tags=["console"], summary="시험 콘솔: 권한(IAM) 바꾸기 → 다음 요청부터 바로 적용")
def console_save_iam(users: dict = Body(...), grants: list[dict] = Body(default=[])):
    for name, info in users.items():
        if info.get("clearance") not in LEVELS:
            raise HTTPException(422, f"{name}: 열람 등급은 {', '.join(LEVELS)} 중 하나")
        if info.get("status") not in ("active", "suspended"):
            raise HTTPException(422, f"{name}: 상태는 active 또는 suspended")
        if not isinstance(info.get("roles", []), list):
            raise HTTPException(422, f"{name}: roles 는 목록")
    for g in grants:
        if g.get("user") not in users or not g.get("dataset") or not g.get("purpose"):
            raise HTTPException(422, f"승인 항목 오류 (사용자·데이터셋·목적 필수): {g}")
        try:
            date.fromisoformat(str(g.get("expires")))
        except ValueError:
            raise HTTPException(422, f"만료일은 YYYY-MM-DD: {g.get('expires')}")
        g["pii"] = bool(g.get("pii"))
    data = {"_설명": load_iam().get("_설명", ""), "users": users, "grants": grants}
    STORE_DIR.mkdir(exist_ok=True)
    IAM_EDIT_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {**load_iam(), "edited": True}


@app.post("/console/iam/reset", tags=["console"], summary="시험 콘솔: 권한을 기본 시나리오(data_platform_iam.json)로 되돌림")
def console_reset_iam():
    IAM_EDIT_FILE.unlink(missing_ok=True)
    return {**load_iam(), "edited": False}


@app.get("/console/raw", tags=["console"], summary="시험 콘솔: 권한과 무관한 원본 데이터 (비교용)")
def console_raw():
    return {"employees": EMPLOYEES, "deals": DEALS, "customers": CUSTOMERS,
            "documents": [doc_meta(d) for d in STORE.docs.values()]}


@app.delete("/audit/decisions", tags=["console"], summary="시험 콘솔: 판단 기록 비우기")
def clear_decisions():
    DECISIONS.clear()
    return {"cleared": True}


# ---------- 시험 콘솔: 원본 데이터 추가·수정·삭제 (실제 데이터 플랫폼이 생기기 전까지 시험 데이터를 바꿔 보는 용도) ----------

DATA_EDIT_FILE = STORE_DIR / "data.json"  # 콘솔에서 고친 데이터 (있으면 시작할 때 이것을 쓴다)
DATASETS = {
    "employees": {"label": "인사 (hr)", "key": "employee_id", "rows": EMPLOYEES},
    "deals": {"label": "영업 (sales)", "key": "deal_id", "rows": DEALS},
    "customers": {"label": "고객 (customers)", "key": "customer_id", "rows": CUSTOMERS},
}
for _d in DATASETS.values():
    _d["defaults"] = copy.deepcopy(_d["rows"])
    # 항목과 형식은 기본 데이터에서 정한다 (숫자 항목은 숫자로 저장해야 합계·비교가 맞는다)
    _d["columns"] = [{"name": k, "type": "number" if isinstance(v, (int, float)) and not isinstance(v, bool) else "text"}
                     for k, v in _d["defaults"][0].items()]


def _replace_rows(dataset: dict, rows: list[dict]) -> None:
    dataset["rows"][:] = rows  # 조회 API 가 같은 리스트를 보고 있으므로 리스트 자체는 바꾸지 않는다


def _load_data_edits() -> bool:
    if not DATA_EDIT_FILE.exists():
        return False
    saved = json.loads(DATA_EDIT_FILE.read_text(encoding="utf-8"))
    for name, dataset in DATASETS.items():
        if isinstance(saved.get(name), list):
            _replace_rows(dataset, saved[name])
    return True


def _save_data_edits() -> None:
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    DATA_EDIT_FILE.write_text(json.dumps({n: d["rows"] for n, d in DATASETS.items()}, ensure_ascii=False, indent=2),
                              encoding="utf-8")


def _dataset(name: str) -> dict:
    if name not in DATASETS:
        raise HTTPException(404, f"없는 데이터 묶음: {name} (가능: {', '.join(DATASETS)})")
    return DATASETS[name]


def _clean_row(dataset: dict, row: dict) -> dict:
    """정해진 항목만, 정해진 형식으로. 빈 값은 text 는 빈 문자열, number 는 0."""
    clean = {}
    for col in dataset["columns"]:
        value = row.get(col["name"])
        if col["type"] == "number":
            try:
                clean[col["name"]] = int(float(value)) if value not in (None, "") else 0
            except (TypeError, ValueError):
                raise HTTPException(422, f"{col['name']} 은(는) 숫자여야 합니다")
        else:
            clean[col["name"]] = "" if value is None else str(value).strip()
    if not clean[dataset["key"]]:
        raise HTTPException(422, f"{dataset['key']} 은(는) 비울 수 없습니다")
    return clean


_DATA_EDITED = _load_data_edits()


@app.get("/console/data", tags=["console"], summary="시험 콘솔: 고칠 수 있는 원본 데이터 (묶음별 항목·행)")
def console_data():
    return {"edited": DATA_EDIT_FILE.exists(), "note": NOTE,
            "datasets": {n: {"label": d["label"], "key": d["key"], "columns": d["columns"], "rows": d["rows"]}
                         for n, d in DATASETS.items()}}


@app.post("/console/data/{name}", tags=["console"], status_code=201, summary="시험 콘솔: 행 추가 → 다음 조회부터 바로 반영")
def console_add_row(name: str, row: dict = Body(...)):
    dataset = _dataset(name)
    clean = _clean_row(dataset, row)
    if any(r[dataset["key"]] == clean[dataset["key"]] for r in dataset["rows"]):
        raise HTTPException(409, f"이미 있는 {dataset['key']}: {clean[dataset['key']]}")
    dataset["rows"].append(clean)
    _save_data_edits()
    return clean


@app.put("/console/data/{name}/{key}", tags=["console"], summary="시험 콘솔: 행 수정 (키는 바꿀 수 없음)")
def console_update_row(name: str, key: str, row: dict = Body(...)):
    dataset = _dataset(name)
    index = next((i for i, r in enumerate(dataset["rows"]) if str(r[dataset["key"]]) == key), None)
    if index is None:
        raise HTTPException(404, f"없는 {dataset['key']}: {key}")
    clean = _clean_row(dataset, {**dataset["rows"][index], **row, dataset["key"]: key})
    dataset["rows"][index] = clean
    _save_data_edits()
    return clean


@app.delete("/console/data/{name}/{key}", tags=["console"], summary="시험 콘솔: 행 삭제")
def console_delete_row(name: str, key: str):
    dataset = _dataset(name)
    remaining = [r for r in dataset["rows"] if str(r[dataset["key"]]) != key]
    if len(remaining) == len(dataset["rows"]):
        raise HTTPException(404, f"없는 {dataset['key']}: {key}")
    _replace_rows(dataset, remaining)
    _save_data_edits()
    return {"deleted": key}


@app.post("/console/data-reset", tags=["console"], summary="시험 콘솔: 원본 데이터를 처음 상태로 되돌림")
def console_reset_data():
    for dataset in DATASETS.values():
        _replace_rows(dataset, copy.deepcopy(dataset["defaults"]))
    DATA_EDIT_FILE.unlink(missing_ok=True)
    return console_data()


# ---------- 시험 콘솔: 범용 테이블 만들기·고치기·CSV (포털 '데이터 플랫폼 (MOCK)' 화면이 쓴다) ----------

def _console(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except TableError as e:
        raise HTTPException(e.status, str(e))


@app.get("/console/tables", tags=["console"], summary="시험 콘솔: 테이블 목록 (컬럼·권한·행 수)과 권한 설정에 쓸 사용자·부서·역할")
def console_tables():
    users = load_iam()["users"]
    return {"tables": TABLES.catalog(), "note": NOTE,
            "principals": {"users": [{"username": u, "name": i.get("name"), "department": i.get("department"),
                                      "roles": i.get("roles") or [], "status": i.get("status")} for u, i in users.items()],
                           "departments": sorted({i.get("department") for i in users.values() if i.get("department")}),
                           "roles": sorted({r for i in users.values() for r in i.get("roles") or []})}}


@app.post("/console/tables", tags=["console"], status_code=201, summary="시험 콘솔: 빈 테이블 만들기 (컬럼 지정)")
def console_create_table(name: str = Body(...), columns: list[dict] = Body(...), label: str | None = Body(None),
                         description: str | None = Body(None)):
    return _console(TABLES.create, name, columns, label, description)


@app.post("/console/tables/import", tags=["console"],
          summary="시험 콘솔: CSV 올리기. mode=create(새 테이블) | replace(전체 교체, 컬럼도 CSV 대로) | append(행 추가)")
async def console_import_csv(name: str = Form(...), mode: str = Form("create"), label: str | None = Form(None),
                             file: UploadFile = File(...)):
    return _console(TABLES.import_csv, name, await file.read(), mode, label)


@app.post("/console/tables-reset", tags=["console"], summary="시험 콘솔: 모든 테이블을 지우고 기본 테이블만 다시 만든다")
def console_reset_tables():
    TABLES.reset()
    return console_tables()


@app.get("/console/tables/{name}/rows", tags=["console"], summary="시험 콘솔: 원본 행 (권한 적용 전). q = 값에 들어 있는 글자")
def console_table_rows(name: str, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500), q: str | None = None):
    return {"table": _console(TABLES.get, name), **_console(TABLES.rows, name, offset, limit, q)}


@app.get("/console/tables/{name}/export", tags=["console"], summary="시험 콘솔: 테이블을 CSV 로 내려받기 (다시 올릴 수 있는 형식)")
def console_export_csv(name: str):
    meta = _console(TABLES.get, name)
    return Response(TABLES.export_csv(meta["name"]), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(meta['name'])}.csv"})


@app.patch("/console/tables/{name}", tags=["console"], summary="시험 콘솔: 이름표·설명·컬럼 설명·권한 바꾸기 → 다음 조회부터 바로 적용")
def console_update_table(name: str, label: str | None = Body(None), description: str | None = Body(None),
                         columns: list[dict] | None = Body(None), policy: dict | None = Body(None)):
    return _console(TABLES.update, name, label, description, columns, policy)


@app.delete("/console/tables/{name}", tags=["console"], summary="시험 콘솔: 테이블 삭제")
def console_delete_table(name: str):
    _console(TABLES.delete, name)
    return {"deleted": name}


@app.post("/console/tables/{name}/columns", tags=["console"], status_code=201, summary="시험 콘솔: 컬럼 추가 (기존 행은 빈 값)")
def console_add_column(name: str, column: dict = Body(...)):
    return _console(TABLES.add_column, name, column)


@app.delete("/console/tables/{name}/columns/{column}", tags=["console"], summary="시험 콘솔: 컬럼 삭제")
def console_drop_column(name: str, column: str):
    return _console(TABLES.drop_column, name, column)


@app.post("/console/tables/{name}/rows", tags=["console"], status_code=201, summary="시험 콘솔: 행 추가")
def console_add_table_row(name: str, row: dict = Body(...)):
    return _console(TABLES.add_row, name, row)


@app.put("/console/tables/{name}/rows/{rid}", tags=["console"], summary="시험 콘솔: 행 수정")
def console_update_table_row(name: str, rid: int, row: dict = Body(...)):
    return _console(TABLES.update_row, name, rid, row)


@app.delete("/console/tables/{name}/rows/{rid}", tags=["console"], summary="시험 콘솔: 행 삭제")
def console_delete_table_row(name: str, rid: int):
    _console(TABLES.delete_row, name, rid)
    return {"deleted": rid}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT)
