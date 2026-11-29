r"""MOCK 데이터 플랫폼의 범용 테이블: CSV 올리기, 테이블·컬럼·행 권한, 읽기 전용 SQL, 판단 기록.

    .\.venv\Scripts\python.exe tests\unit_dp_tables.py

서버를 띄우지 않고 프로세스 안에서 시험한다 (임시 폴더를 저장소로 써서 실제 MOCK 데이터는 건드리지 않음).
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["MOCK_DP_STORE_DIR"] = tempfile.mkdtemp(prefix="dp_tables_test_")
sys.path.insert(0, str(ROOT / "mock_systems"))

from fastapi.testclient import TestClient  # noqa: E402

import data_platform as dp  # noqa: E402
from dp_tables import infer_columns, normalize_headers, parse_csv  # noqa: E402

client = TestClient(dp.app)


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


def as_user(user: str | None) -> dict:
    return {"X-Platform-Identity": dp.sign_console(user, "tables")} if user else {}


def sql(user: str | None, query: str, **params):
    return client.get("/tables/query", params={"sql": query, **params}, headers=as_user(user))


def rows(user: str, query: str) -> list[dict]:
    r = sql(user, query)
    assert r.status_code == 200, (r.status_code, r.text)
    return r.json()["rows"]


def upload(name: str, text: str, mode: str = "create", encoding: str = "utf-8"):
    return client.post("/console/tables/import", data={"name": name, "mode": mode},
                       files={"file": (f"{name}.csv", text.encode(encoding), "text/csv")})


# ---------- CSV 읽기 ----------
header, body = parse_csv("이름;금액\n가;1,000\n나;20\n".encode("cp949"))
check(header == ["이름", "금액"] and body == [["가", "1,000"], ["나", "20"]], "CSV: CP949 + 세미콜론 구분자 읽기")
names, renamed = normalize_headers(["고객 이름", "2026 매출", "고객 이름", ""])
check(names == ["고객_이름", "c_2026_매출", "고객_이름_2", "col4"] and "c_2026_매출" in renamed,
      "CSV: 머리글을 컬럼 이름으로 (공백→_, 숫자로 시작하면 c_ 붙임, 겹치면 번호, 빈 머리글은 colN)")
cols = infer_columns(["a", "b", "c", "d"], [["1", "010-1234", "007", ""], ["2,500", "x", "12", ""], ["-3.5", "", "5", ""]])
check([c["type"] for c in cols] == ["number", "text", "text", "text"],
      "CSV: 형식 추정 (숫자만 있으면 number, 0 으로 시작하는 값·빈 컬럼은 text)")

# ---------- 기본 테이블 · 신원 ----------
seed = {t["name"]: t for t in client.get("/console/tables").json()["tables"]}
HR = {"인사_부서", "인사_직원", "인사_근태", "인사_휴가", "인사_급여", "인사_평가"}
BASIC = {"voc_tickets", "site_equipment", "contracts"}
check(set(seed) == BASIC | HR and seed["voc_tickets"]["row_count"] == 12 and seed["인사_직원"]["row_count"] == 37,
      "기본 테이블 9개(업무 3 + 인사 6)가 처음 한 번 만들어짐")
check(sql(None, "SELECT 1").status_code == 401, "신원 토큰 없이 조회 → 401")
check(sql("user_c", "SELECT 1").status_code == 403, "데이터 권한 정지 사용자 → 403")
check(sql("nobody", "SELECT 1").status_code == 403, "데이터 플랫폼 미등록 사용자 → 403")

# ---------- 행 필터 · 마스킹 (voc_tickets: 내 부서 행만, 고객 이름·연락처 마스킹) ----------
a = rows("user_a2", "SELECT ticket_id, department, customer_name, customer_phone FROM voc_tickets ORDER BY ticket_id")
check(len(a) == 7 and {r["department"] for r in a} == {"부서A"}, "행 필터: 부서A 사용자는 부서A 담당 7건만")
check(a[0]["customer_name"] == "홍***" and a[0]["customer_phone"] == "0***", "마스킹: 고객 이름·연락처는 첫 글자만")
b = rows("user_b", "SELECT count(*) AS n FROM voc_tickets")
check(b[0]["n"] == 5, "행 필터: 부서B 사용자는 집계도 부서B 5건 기준")
check(rows("admin", "SELECT count(*) AS n FROM voc_tickets")[0]["n"] == 0, "행 필터: 플랫폼 관리자도 자기 부서 건이 없으면 0건 (직무 분리)")
check(rows("user_a2", "SELECT count(*) AS n FROM voc_tickets WHERE customer_name = '홍길동'")[0]["n"] == 0,
      "마스킹된 값은 WHERE 로도 맞춰 볼 수 없음")

# ---------- 테이블 권한 · 컬럼 숨김 · 전체 열람 (contracts: 부서A만, 본인 담당만, 마진율 숨김, 영업 관리자는 전부) ----------
r = sql("user_b", "SELECT * FROM contracts")
check(r.status_code == 403 and "TBL-1" in r.json()["detail"]["policy"], "테이블 권한: 부서B 사용자는 contracts 조회 거부(403)")
mine = rows("user_a2", "SELECT * FROM contracts")
check(len(mine) == 3 and {x["owner"] for x in mine} == {"user_a2"} and "margin_rate" not in mine[0],
      "행 필터(본인) + 컬럼 숨김: 사원은 본인 계약 3건, 마진율 컬럼 없음")
r = sql("user_a2", "SELECT contract_id FROM contracts WHERE margin_rate > 0.3")
check(r.status_code == 400 and "숨겨진 컬럼" in r.json()["detail"], "숨긴 컬럼은 조건으로도 쓸 수 없고 사유를 알려 줌")
full = rows("user_a", "SELECT contract_id, margin_rate FROM contracts")
check(len(full) == 6 and full[0]["margin_rate"] is not None, "전체 열람: 영업 관리자는 6건 전부와 마진율까지")
check(len(rows("user_b", "SELECT * FROM site_equipment")) == 8, "제한 없는 테이블은 등록 사용자 누구나 전체")

listed = {t["table"]: t for t in client.get("/tables/tables", headers=as_user("user_b")).json()["tables"]}
check(set(listed) == {"voc_tickets", "site_equipment"} | HR, "list_tables: 조회할 수 없는 테이블은 목록에도 없음")
check(any(c.get("masked") for c in listed["voc_tickets"]["columns"]) and "내 부서" in listed["voc_tickets"]["restrictions"],
      "list_tables: 나에게 적용되는 제한(행 필터·마스킹)을 알려 줌")
d = client.get("/tables/tables/voc_tickets", headers=as_user("user_b")).json()
check(d["visible_rows"] == 5 and len(d["sample_rows"]) == 3 and d["sample_rows"][0]["customer_name"].endswith("***"),
      "describe_table: 내게 보이는 행 수와 마스킹된 예시 행")
check(client.get("/tables/tables/contracts", headers=as_user("user_b")).status_code == 403, "describe_table: 권한 없는 테이블 403")
mine = client.get("/tables/my-access", headers=as_user("user_b")).json()
check(mine["denied_tables"] == ["contracts"], "my_table_access: 조회할 수 없는 테이블을 알려 줌")

# ---------- 읽기 전용 ----------
for bad in ("DELETE FROM voc_tickets", "UPDATE voc_tickets SET status = 'x'", "DROP TABLE voc_tickets",
            "INSERT INTO voc_tickets (ticket_id) VALUES ('x')", "SELECT 1; DELETE FROM voc_tickets",
            "WITH x AS (SELECT 1) DELETE FROM voc_tickets", "PRAGMA table_info(voc_tickets)",
            "SELECT * FROM voc_tickets; SELECT 2"):
    r = sql("user_a", bad)
    check(r.status_code == 403 and "SQL-1" in r.json()["detail"]["policy"], f"읽기 전용: 거부 — {bad[:40]}")
check(client.get("/console/tables/voc_tickets/rows").json()["total"] == 12, "거부된 SQL 뒤에도 데이터는 그대로")
r = sql("user_a", "SELECT nope FROM voc_tickets")
check(r.status_code == 400 and "SQL 오류" in r.json()["detail"], "틀린 SQL → 400 과 오류 내용")
r = sql("user_a", "SELECT * FROM no_such_table")
check(r.status_code == 400 and "list_tables" in r.json()["detail"], "없는 테이블 → 400 과 안내")
r = sql("user_a", "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT count(*) FROM c")
check(r.status_code == 400 and "중단" in r.json()["detail"], "끝나지 않는 조회는 시간 제한으로 중단")
r = sql("user_a", "SELECT * FROM site_equipment", max_rows=3)
check(r.json()["row_count"] == 3 and r.json()["truncated"] is True, "max_rows 로 결과 행 수 제한")
joined = rows("user_a", "SELECT e.region, count(*) AS n FROM site_equipment e JOIN voc_tickets v ON v.region = e.region "
                        "GROUP BY e.region ORDER BY n DESC")
check(joined and joined[0]["region"] == "서울", "여러 테이블 JOIN·집계")

# ---------- 인사 분석 테이블 (한글 테이블·컬럼 이름, 사람마다 다른 범위) ----------
HEADCOUNT = ("SELECT d.부서, d.정원, count(e.사번) AS 현재인원 FROM 인사_부서 d LEFT JOIN 인사_직원 e "
             "ON e.부서 = d.부서 AND e.재직상태 = '재직' GROUP BY d.부서 ORDER BY d.부서")
head = {r["부서"]: (r["정원"], r["현재인원"]) for r in rows("user_a2", HEADCOUNT)}
check(head == {"부서A": (9, 8), "부서B": (7, 6), "부서C": (8, 7), "플랫폼팀": (6, 6), "경영지원팀": (5, 5)},
      "인사: 부서별 정원·현재 인원은 누구나 같은 답 (한글 이름 JOIN·집계)")
me = rows("user_a2", "SELECT 이름, 연락처 FROM 인사_직원 WHERE 사번 = 'E1004'")
check(me == [{"이름": "김민준", "연락처": "0***"}], "인사: 직원 명부는 누구나 보지만 연락처는 마스킹")
r = sql("user_a", "SELECT 퇴사사유, count(*) FROM 인사_직원 WHERE 재직상태 = '퇴직' GROUP BY 퇴사사유")
check(r.status_code == 400 and "숨겨진 컬럼" in r.json()["detail"], "인사: 팀장에게도 퇴사 사유는 숨김")
why = {r["퇴사사유"]: r["n"] for r in rows("user_b", "SELECT 퇴사사유, count(*) AS n FROM 인사_직원 "
                                                 "WHERE 퇴사일 >= '2026-01-01' GROUP BY 퇴사사유")}
check(why == {"이직": 3, "건강": 1}, "인사: 인사 담당은 퇴사 사유까지 (2026년 퇴사 4명)")
OVERTIME = "SELECT 부서, round(avg(초과근무시간), 1) AS 평균 FROM 인사_근태 GROUP BY 부서 ORDER BY 평균 DESC"
check([r["부서"] for r in rows("user_a", OVERTIME)] == ["부서A"], "인사: 근태는 자기 부서만 (부서A 팀장 → 부서A)")
check([r["부서"] for r in rows("admin", OVERTIME)] == ["플랫폼팀"], "인사: 근태는 자기 부서만 (플랫폼 관리자 → 플랫폼팀)")
every = rows("user_b", OVERTIME)
check(len(every) == 5 and every[0]["부서"] == "부서A" and every[0]["평균"] > 2 * every[-1]["평균"],
      "인사: 인사 담당은 5개 부서 전부 (초과근무는 부서A 가 가장 많음)")
pay = rows("user_a2", "SELECT 연도, 사번, 기본연봉 FROM 인사_급여 ORDER BY 연도")
check([(r["연도"], r["사번"]) for r in pay] == [(2025, "E1002"), (2026, "E1002")] and pay[1]["기본연봉"] == 46000000,
      "인사: 연봉은 본인 행만 (사번으로 본인 판단)")
check(rows("user_a", "SELECT count(*) AS n FROM 인사_평가")[0]["n"] == 2, "인사: 팀장도 평가는 본인 것만")
by_grade = rows("user_b", "SELECT 직급, count(*) AS n, round(avg(기본연봉)) AS 평균 FROM 인사_급여 WHERE 연도 = 2026 GROUP BY 직급")
check(sum(r["n"] for r in by_grade) == 36 and len(by_grade) == 5, "인사: 인사 담당은 직급별 연봉 통계 (2026년 36명)")
check(sql("user_c", "SELECT * FROM 인사_부서").status_code == 403, "인사: 데이터 권한 정지 사용자는 누구나 보는 테이블도 403")

# ---------- 판단 기록 (실행한 SQL 포함) ----------
log = client.get("/audit/decisions", params={"service": "tables", "limit": 200}).json()
check(any(x["decision"] == "deny" and x.get("sql") == "DELETE FROM voc_tickets" for x in log), "판단 기록: 거부된 SQL 이 남음")
check(any(x["decision"] == "filter" and x.get("tables") == ["voc_tickets"] and x.get("sql", "").startswith("SELECT ticket_id")
          and x["user"] == "user_a2" and x.get("rows") == 7 for x in log), "판단 기록: 누가·어떤 테이블·실행한 SQL·행 수")

# ---------- CSV 올리기: 새 테이블 → 행 추가 → 전체 교체 ----------
r = upload("출동_기록", "출동 번호,지역,소요 분,담당 부서\nD-1,서울,12,부서A\nD-2,부산,31,부서B\n")
check(r.status_code == 200 and r.json()["rows_imported"] == 2 and r.json()["created"] is True, "CSV: 새 테이블(한글 이름) 만들기")
t = r.json()["table"]
check([(c["name"], c["type"]) for c in t["columns"]] == [("출동_번호", "text"), ("지역", "text"), ("소요_분", "number"), ("담당_부서", "text")]
      and r.json()["renamed_columns"]["소요_분"] == "소요 분", "CSV: 컬럼 이름·형식 추정과 바뀐 이름 안내")
check(rows("user_b", "SELECT avg(소요_분) AS m FROM 출동_기록")[0]["m"] == 21.5, "새 테이블은 바로 SQL 로 조회됨 (기본: 모든 등록 사용자)")
check(upload("출동_기록", "a\n1\n").status_code == 409, "CSV: 이미 있는 이름으로 새 테이블 → 409")
r = upload("출동_기록", "지역,출동 번호,소요 분\n대전,D-3,8\n", mode="append")
check(r.status_code == 200 and r.json()["table"]["row_count"] == 3, "CSV 행 추가: 컬럼 순서가 달라도, 빠진 컬럼은 빈 값")
check(rows("user_a", "SELECT 담당_부서 FROM 출동_기록 WHERE 출동_번호 = 'D-3'")[0]["담당_부서"] is None, "CSV 행 추가: 빠진 컬럼은 NULL")
check(upload("출동_기록", "지역,모르는컬럼\n대전,x\n", mode="append").status_code == 422, "CSV 행 추가: 없는 컬럼이 있으면 거부")
r = upload("출동_기록", "지역,소요 분\n대전,여덟\n", mode="append")
check(r.status_code == 422 and "2번째 줄" in r.json()["detail"], "CSV 행 추가: 숫자 컬럼에 글자 → 줄 번호와 함께 거부")
check(upload("없는테이블", "a\n1\n", mode="append").status_code == 404, "CSV 행 추가: 없는 테이블 → 404")

client.patch("/console/tables/출동_기록", json={"policy": {"access": "all", "row_filter": {"mode": "department", "column": "담당_부서"},
                                                       "columns": {"지역": "mask", "소요_분": "hide"}}})
r = upload("출동_기록", "출동 번호,담당 부서,결과\nD-9,부서A,정상\n", mode="replace")
p = r.json()["table"]["policy"]
check(r.json()["table"]["row_count"] == 1 and r.json()["dropped_columns"] == ["지역", "소요_분"] and p["columns"] == {}
      and p["row_filter"] == {"mode": "department", "column": "담당_부서"},
      "CSV 전체 교체: 컬럼이 CSV 대로 바뀌고, 남은 컬럼의 권한은 유지·없어진 컬럼의 권한은 정리")
check(upload("1table", "a\n1\n").status_code == 422, "테이블 이름 규칙 (숫자로 시작 불가)")
exported = client.get("/console/tables/출동_기록/export")
check(exported.content.decode("utf-8-sig").splitlines() == ["출동_번호,담당_부서,결과", "D-9,부서A,정상"], "CSV 내려받기 (다시 올릴 수 있는 형식)")

# ---------- 화면용: 테이블·컬럼·행 고치기 ----------
r = client.post("/console/tables", json={"name": "memo", "label": "메모", "columns": [{"name": "title"}, {"name": "score", "type": "number"}]})
check(r.status_code == 201 and r.json()["row_count"] == 0, "빈 테이블 만들기")
row = client.post("/console/tables/memo/rows", json={"title": "첫 줄", "score": "1,200"})
check(row.status_code == 201 and row.json()["score"] == 1200, "행 추가 (숫자 컬럼은 숫자로)")
rid = row.json()["_rid"]
check(client.post("/console/tables/memo/rows", json={"title": "x", "score": "abc"}).status_code == 422, "행 추가: 숫자 컬럼에 글자 → 422")
check(client.put(f"/console/tables/memo/rows/{rid}", json={"score": 7}).json() == {"_rid": rid, "title": "첫 줄", "score": 7},
      "행 수정 (보낸 컬럼만 바뀜)")
check(client.post("/console/tables/memo/columns", json={"name": "note", "description": "비고"}).status_code == 201, "컬럼 추가")
check(rows("user_a", "SELECT title, note FROM memo")[0] == {"title": "첫 줄", "note": None}, "추가한 컬럼은 기존 행에서 NULL")
found = client.get("/console/tables/memo/rows", params={"q": "첫"}).json()
check(found["total"] == 1 and client.get("/console/tables/memo/rows", params={"q": "title"}).json()["total"] == 0,
      "행 찾기: 값에서만 찾음 (컬럼 이름은 제외)")
r = client.patch("/console/tables/memo", json={"policy": {"row_filter": {"mode": "owner", "column": "없는컬럼"}}})
check(r.status_code == 422, "권한: 없는 컬럼을 행 필터 기준으로 쓸 수 없음")
client.patch("/console/tables/memo", json={"policy": {"access": "restricted", "allow": {"users": ["user_b"]}}})
check(sql("user_a", "SELECT * FROM memo").status_code == 403 and sql("user_b", "SELECT * FROM memo").status_code == 200,
      "권한 변경은 다음 조회부터 바로 적용 (지정한 사용자만)")
check(rows("user_a", "SELECT memo FROM (SELECT '메모' AS memo)") == [{"memo": "메모"}],
      "권한 없는 테이블과 이름만 같은 컬럼은 거부하지 않음")
check(client.delete(f"/console/tables/memo/rows/{rid}").status_code == 200 and client.delete("/console/tables/memo/columns/note").status_code == 200,
      "행 삭제 · 컬럼 삭제")
check(client.delete("/console/tables/memo").status_code == 200 and client.get("/console/tables/memo/rows").status_code == 404, "테이블 삭제")

# ---------- 처음 상태로 ----------
client.delete("/console/tables/contracts")
after = client.post("/console/tables-reset").json()
check({t["name"] for t in after["tables"]} == BASIC | HR, "처음 상태로: 기본 테이블만 다시 만들어짐")
check({"users", "departments", "roles"} <= set(after["principals"]) and "부서A" in after["principals"]["departments"],
      "화면용 목록에 권한 설정에 쓸 사용자·부서·역할 포함")

# ---------- 기본 테이블은 이름별로 한 번만 (나중에 추가된 기본 테이블은 기존 저장소에도 생김) ----------
import sqlite3  # noqa: E402

import dp_tables  # noqa: E402

for name in HR | {"contracts"}:
    client.delete(f"/console/tables/{name}")
check(dp.TABLES.seed() == [], "지운 기본 테이블은 다시 시작해도 되살리지 않음")
with sqlite3.connect(dp_tables.DB_FILE) as db:  # 인사 테이블이 없던 때 만들어진 저장소 (기록 값이 '1')
    db.execute("UPDATE kv SET value = '1' WHERE key = 'seeded'")
check(set(dp.TABLES.seed()) == HR and dp.TABLES.get("contracts", missing_ok=True) is None,
      "예전 저장소: 새로 추가된 인사 테이블만 생기고, 지운 예전 기본 테이블은 그대로 없음")
dp.TABLES.reset()

# ---------- 보안 담당자 (IAM 역할 security_officer): 모든 서비스 전체 열람 ----------
def svc(user: str, service: str, path: str, **params):
    return client.get(f"/{service}{path}", params=params, headers={"X-Platform-Identity": dp.sign_console(user, service)})


sec = {t["table"]: t for t in client.get("/tables/tables", headers=as_user("security")).json()["tables"]}
check(set(sec) == BASIC | HR and all(t["restrictions"].startswith("전체 열람") for t in sec.values()),
      "보안 담당자: 테이블 9개 모두 전체 열람 (테이블마다 권한을 넣지 않아도)")
v = rows("security", "SELECT customer_name FROM voc_tickets")
check(len(v) == 12 and not any("***" in r["customer_name"] for r in v), "보안 담당자: 행 필터·마스킹 없이 VOC 12건")
c6 = rows("security", "SELECT contract_id, margin_rate FROM contracts")
check(len(c6) == 6 and c6[0]["margin_rate"] is not None, "보안 담당자: 부서 한정 테이블(contracts)과 숨긴 컬럼까지")
emps = svc("security", "hr", "/employees").json()["employees"]
check(len(emps) == 7 and all("salary" in e for e in emps), "보안 담당자: 인사정보 전 직원 전체 항목 (HR-5)")
check(len(svc("security", "sales", "/deals").json()["deals"]) == len(dp.DEALS), "보안 담당자: 영업 건 전체 (SALES-5)")
d = svc("security", "documents", "/search").json()
check(d["hidden_count"] == 0 and len(d["documents"]) == len(dp.STORE.docs), "보안 담당자: 등급·부서 한정 없이 모든 문서 (DOC-3)")
cu = svc("security", "customers", "/search")
check(cu.status_code == 200 and len(cu.json()["customers"]) == 5 and "*" not in cu.json()["customers"][0]["name"],
      "보안 담당자: 고객 정보를 승인 없이 개인정보까지 (CUS-4), 한 번에 5건 제한은 그대로")
check(svc("admin", "sales", "/deals").status_code == 403 and svc("admin", "customers", "/search").status_code == 403,
      "플랫폼 관리자는 여전히 데이터 권한 없음 (직무 분리 유지)")

# ---------- 기존 서비스는 그대로 ----------
check(client.get("/sales/summary", headers={"X-Platform-Identity": dp.sign_console("user_a", "sales")}).status_code == 200,
      "기존 서비스(영업)는 그대로 동작")
check("tables" in client.get("/").json()["services"] and "/query" in client.get("/tables/openapi.json").json()["paths"],
      "서비스 목록과 OpenAPI 명세에 tables 추가 (커넥터 등록용)")
print("\n모든 항목 통과")
