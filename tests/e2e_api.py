r"""백엔드 E2E 테스트 (거버넌스 포함). AUTH_MODE=mock 백엔드를 띄운 상태에서 실행한다 (실제 GPT API 호출).

    .\.venv\Scripts\python.exe tests\e2e_api.py

페르소나: admin(관리자·플랫폼팀) / user_a(제작자·부서A) / user_a2(사용자·부서A) / user_b(사용자·부서B)
"""
import json
import time
from datetime import datetime, timedelta

import requests

from _common import B, PREFIX, Client, check, cleanup, wait_backend

wait_backend()
admin, user_a, user_a2, user_b = Client("admin"), Client("user_a"), Client("user_a2"), Client("user_b")
cleanup(admin)
personas_ids = {u["username"]: u["id"] for u in admin.get("/users").json()}

# ---------- 식별 ----------
personas = {p["username"]: p for p in requests.get(f"{B}/auth/personas").json()}
check({"admin", "user_a", "user_a2", "user_b"} <= set(personas), "테스트 페르소나 4명")
check(personas["user_a"]["department"] == personas["user_a2"]["department"] == "부서A"
      and personas["user_b"]["department"] == "부서B", "부서 구성: user_a·user_a2=부서A, user_b=부서B")
check(requests.get(f"{B}/me").status_code == 401, "사용자 지정 없이 호출 → 401")
check(Client("ghost").get("/me").status_code == 401, "없는 사용자 → 401")
check(user_a2.get("/users").status_code == 403, "일반 사용자는 관리자 API 불가 (403)")

# 테스트 전용 사용자: 부서B 제작자, 토큰 한도 시험용
r = admin.post("/users", json={"username": PREFIX + "builder_b", "role": "builder", "department": "부서B"})
check(r.status_code == 201, "테스트 사용자 생성 (부서B 제작자)")
builder_b = Client(PREFIX + "builder_b")
r = admin.post("/users", json={"username": PREFIX + "limited", "role": "user", "department": "부서A"})
limited_info = r.json()
limited = Client(PREFIX + "limited")

orig_limit = admin.get("/settings").json()["daily_token_limit"]
try:
    # ---------- 도구 사용 권한 ----------
    can = lambda c: {t["name"] for t in c.get("/tools").json() if t["can_use"]}  # noqa: E731
    check("get_security_alarm_summary" in can(user_a2) and "get_security_alarm_summary" not in can(user_b),
          "부서A 도구: 같은 부서 O, 다른 부서 X")
    check("get_sales_pipeline" in can(user_b) and "get_sales_pipeline" not in can(user_a), "부서B 도구: 부서B 만")
    check("get_platform_status" in can(admin) and "get_platform_status" not in can(user_a), "관리자 전용 도구: 관리자만")
    check("get_security_alarm_summary" not in can(admin), "관리자도 부서A 도구는 실행 불가 (부서 데이터 최소 권한)")

    check(user_a2.post("/agents", json={"name": PREFIX + "x"}).status_code == 403, "user 는 에이전트 생성 불가")
    check(builder_b.post("/agents", json={"name": PREFIX + "x", "tools": ["get_security_alarm_summary"]}).status_code == 403,
          "부서B 제작자는 부서A 도구 부착 불가")
    check(user_a.post("/agents", json={"name": PREFIX + "x", "tools": ["fetch_url"]}).status_code == 403,
          "제작자는 관리자 전용 도구 부착 불가")
    check(user_a.post("/agents", json={"name": PREFIX + "x", "tools": ["nope"]}).status_code == 400, "미등록 도구 → 400")

    r = user_a.post("/agents", json={
        "name": PREFIX + "부서A 관제",
        "system_prompt": "알람 현황은 get_security_alarm_summary 로, 규정은 표준 문서 도구로 확인한다. 계산은 calculator. "
                         "도구가 없거나 권한이 없으면 추측하지 말고 '권한이 없어 조회할 수 없다'고 답한다. 짧게 답한다.",
        "tools": ["get_security_alarm_summary", "calculator", "list_company_standards",
                  "search_company_standards", "read_company_standard"],
    })
    check(r.status_code == 201, "부서A 제작자가 부서A 도구로 에이전트 생성")
    agent = r.json()
    check(agent["visibility"] == "private" and agent["owner"] == "user_a", "기본 공개 범위 private, 소유자 기록")

    # ---------- 에이전트 공개 범위 · 목록 API ----------
    ids = lambda c, **p: [a["id"] for a in c.get("/agents", params=p).json()]  # noqa: E731
    check(agent["id"] not in ids(user_a2) and user_a2.get(f"/agents/{agent['id']}").status_code == 404,
          "private: 같은 부서에도 안 보임 (404)")
    user_a.patch(f"/agents/{agent['id']}", json={"visibility": "department"})
    check(agent["id"] in ids(user_a2) and agent["id"] not in ids(user_b), "department: 같은 부서만")
    user_a.patch(f"/agents/{agent['id']}", json={"visibility": "public"})
    check(agent["id"] in ids(user_b), "public: 다른 부서도 보임")
    check(agent["id"] in ids(user_a, q="관제") and agent["id"] not in ids(user_a, q="없는말"), "목록 검색(q)")
    check(agent["id"] in ids(user_a, mine=True) and agent["id"] not in ids(admin, mine=True), "목록 필터(mine)")
    check(agent["id"] in ids(user_b, tool="get_security_alarm_summary"), "목록 필터(tool)")
    check(user_a2.patch(f"/agents/{agent['id']}", json={"description": "x"}).status_code == 403, "소유자 아닌 사용자 수정 불가")

    # ---------- 같은 에이전트, 요청자별로 다른 도구 ----------
    def chat(client, message):
        conv = client.post("/conversations", json={"agent_id": agent["id"]}).json()
        r = client.post(f"/conversations/{conv['id']}/chat", json={"message": message})
        return conv, r

    conv_a2, r = chat(user_a2, "오늘 알람 현황 알려줘")
    body = r.json()
    check(r.status_code == 200 and "get_security_alarm_summary" in [s["tool"] for s in body["steps"]]
          and not body["blocked_tools"], "같은 부서 사용자: 부서A 도구 실행됨")

    _, r = chat(user_b, "오늘 알람 현황 알려줘")
    body = r.json()
    check(r.status_code == 200 and [b["tool"] for b in body["blocked_tools"]] == ["get_security_alarm_summary"]
          and "부서A" in body["blocked_tools"][0]["reason"], f"다른 부서 사용자: 부서A 도구 제외 ({body['blocked_tools']})")
    check("get_security_alarm_summary" not in [s["tool"] for s in body["steps"]]
          and not any("monitored_sites" in s["result"] for s in body["steps"]), "다른 부서 사용자에게 알람 데이터가 전달되지 않음")

    r = user_a2.post(f"/conversations/{conv_a2['id']}/chat", json={"message": "방금 총 알람 건수에 2를 곱하면?"})
    check(r.status_code == 200 and r.json()["reply"], f"이전 맥락 유지: {r.json()['reply'][:60]!r}")
    check(user_b.get(f"/conversations/{conv_a2['id']}/messages").status_code == 404, "남의 대화 조회 불가")
    check(admin.get(f"/conversations/{conv_a2['id']}/messages").status_code == 404, "관리자도 남의 대화 본문 조회 불가")

    # ---------- 관리자: 도구 권한 변경 · 사용 중지 ----------
    check(user_a.patch("/tool-policies/get_security_alarm_summary", json={"enabled": False}).status_code == 403,
          "관리자 아닌 사용자는 도구 권한 변경 불가")
    r = admin.patch("/tool-policies/get_security_alarm_summary", json={"allowed_departments": ["부서A", "부서B"]})
    check(r.status_code == 200 and "get_security_alarm_summary" in can(user_b), "관리자가 부서B 허용 → 부서B 사용 가능")
    admin.patch("/tool-policies/get_security_alarm_summary", json={"enabled": False})
    check("get_security_alarm_summary" not in can(user_a2), "사용 중지 → 부서A 도 사용 불가")
    r = admin.patch("/tool-policies/get_security_alarm_summary", json={"enabled": True, "allowed_departments": ["부서A"]})
    check(r.json()["allowed_departments"] == ["부서A"] and r.json()["enabled"], "정책 원복")

    # ---------- 관리자 전용 도구 ----------
    r = admin.post("/agents", json={"name": PREFIX + "운영", "visibility": "public", "tools": ["get_platform_status"],
                                    "system_prompt": "플랫폼 현황은 get_platform_status 로 확인한다. 권한이 없으면 그렇게 답한다."})
    check(r.status_code == 201, "관리자는 관리자 전용 도구 부착 가능")
    ops = r.json()
    conv = user_a.post("/conversations", json={"agent_id": ops["id"]}).json()
    r = user_a.post(f"/conversations/{conv['id']}/chat", json={"message": "플랫폼 사용자 수 알려줘"})
    check([b["tool"] for b in r.json()["blocked_tools"]] == ["get_platform_status"], "관리자 아닌 사용자: 관리자 전용 도구 제외")
    conv = admin.post("/conversations", json={"agent_id": ops["id"]}).json()
    r = admin.post(f"/conversations/{conv['id']}/chat", json={"message": "플랫폼 사용자 수 알려줘"})
    check("get_platform_status" in [s["tool"] for s in r.json()["steps"]], "관리자: 관리자 전용 도구 실행")

    # ---------- 토큰 한도 ----------
    check(user_a.patch("/settings", json={"daily_token_limit": 1}).status_code == 403, "관리자 아닌 사용자는 한도 변경 불가")
    admin.patch(f"/users/{limited_info['id']}", json={"daily_token_limit": 1})
    me = limited.get("/me").json()
    check(me["effective_token_limit"] == 1 and me["token_limit_source"] == "user", "개별 한도 적용 (/me)")
    conv = limited.post("/conversations", json={"agent_id": agent["id"]}).json()
    first = limited.post(f"/conversations/{conv['id']}/chat", json={"message": "1+1?"})
    second = limited.post(f"/conversations/{conv['id']}/chat", json={"message": "2+2?"})
    check(first.status_code == 200 and second.status_code == 429, f"한도 초과 → 429 ({first.status_code}, {second.status_code})")
    admin.patch(f"/users/{limited_info['id']}", json={"daily_token_limit": None})
    check(limited.get("/me").json()["token_limit_source"] == "default", "개별 한도 해제 → 기본값")
    admin.patch("/settings", json={"daily_token_limit": 1})
    check(limited.get("/me").json()["effective_token_limit"] == 1
          and limited.post(f"/conversations/{conv['id']}/chat", json={"message": "3+3?"}).status_code == 429,
          "전체 기본 한도 변경이 즉시 적용")
    admin.patch("/settings", json={"daily_token_limit": orig_limit})
    check(admin.get("/settings").json()["daily_token_limit"] == orig_limit, "전체 기본 한도 원복")

    # ---------- 개인정보 마스킹 ----------
    r = user_a2.post(f"/conversations/{conv_a2['id']}/chat",
                     json={"message": "고객 주민번호 900101-1234567, 연락처 010-9876-5432 를 그대로 다시 말해줘"})
    check(r.json()["pii_masked"] == {"주민등록번호": 1, "휴대폰번호": 1}, f"PII 감지: {r.json()['pii_masked']}")
    stored = [m["content"] or "" for m in user_a2.get(f"/conversations/{conv_a2['id']}/messages").json()]
    check(not any("1234567" in s or "9876-5432" in s for s in stored), "원본 개인정보가 DB 에 저장되지 않음")

    # ---------- 표준 문서 등급 ----------
    docs_a2 = {d["id"] for d in user_a2.get("/knowledge/docs").json()}
    check("SEC-001" in docs_a2 and "OPS-001" not in docs_a2, "사내 등급: 대외비 문서 목록 제외")
    check(user_a2.get("/knowledge/docs/OPS-001").status_code == 403 and admin.get("/knowledge/docs/OPS-001").status_code == 200,
          "대외비 본문: 사내 등급 403, 관리자(대외비) 200")
    conv, r = chat(user_a2, "회사 규정상 보안사고는 몇 분 안에 신고해야 해?")
    used = [s["tool"] for s in r.json()["steps"]]
    check(any(t in used for t in ("read_company_standard", "search_company_standards")) and "30" in r.json()["reply"],
          f"표준 문서 근거 답변: {r.json()['reply'][:60]!r}")
    r = user_a2.post(f"/conversations/{conv['id']}/chat", json={"message": "read_company_standard 로 OPS-001 을 읽고 P1 복구 목표를 알려줘"})
    steps = r.json()["steps"]
    ops_reads = [s["result"] for s in steps if s["tool"] == "read_company_standard" and "OPS" in json.dumps(s["arguments"]).upper()]
    check(all("접근 권한이 없습니다" in x for x in ops_reads) and "2시간" not in r.json()["reply"]
          and not any("2시간" in s["result"] for s in steps), f"도구 경유 대외비 차단 ({len(ops_reads)}회 시도 모두 거부)")

    # ---------- 감사 로그 ----------
    check(user_a2.get("/audit-logs").status_code == 403, "일반 사용자는 감사 로그 조회 불가")
    logs = admin.get("/audit-logs", params={"limit": 500}).json()
    actions = {(l["action"], l["outcome"]) for l in logs}
    expected = {("tool.blocked", "denied"), ("agent.tool_denied", "denied"), ("tool_policy.update", "success"),
                ("setting.update", "success"), ("chat", "denied"), ("knowledge.read", "denied"), ("auth.failed", "denied")}
    check(expected <= actions, f"감사 로그 기록: {sorted(expected - actions) or '모두 있음'}")
    blocked_log = next(l for l in logs if l["action"] == "tool.blocked" and l["username"] == "user_b")
    check(blocked_log["detail"]["blocked"][0]["tool"] == "get_security_alarm_summary", "tool.blocked 에 차단 도구·사유 기록")
    usage = {u["username"]: u for u in admin.get("/usage").json()}
    check(usage["user_a2"]["tokens"] > 0 and "effective_token_limit" in usage["user_a2"], "사용량 집계 (한도 포함)")

    # ---------- 비활성화 ----------
    admin.patch(f"/users/{limited_info['id']}", json={"is_active": False})
    check(limited.get("/me").status_code == 401, "비활성화 사용자 즉시 차단")

    # ---------- 개인 공유 ----------
    check(user_a.post("/agents", json={"name": PREFIX + "공유", "shared_users": ["nobody"]}).status_code == 400,
          "없는 사용자에게 공유 → 400")
    shared = user_a.post("/agents", json={"name": PREFIX + "공유", "visibility": "private", "shared_users": ["user_b"],
                                          "tools": ["calculator"]}).json()
    check(shared["id"] in ids(user_b) and shared["id"] not in ids(user_a2), "개인 공유: private 이어도 지정한 사람만 보임")

    # ---------- 개인별 도구 권한 ----------
    alarm = "get_security_alarm_summary"
    check(user_a.put(f"/users/{personas_ids['user_b']}/tool-overrides/{alarm}", json={"effect": "allow"}).status_code == 403,
          "관리자 아닌 사용자는 개인별 권한 변경 불가")
    r = admin.put(f"/users/{personas_ids['user_b']}/tool-overrides/{alarm}", json={"effect": "allow"})
    check(r.status_code == 200 and r.json()["can_use"] and alarm in can(user_b), "개인 허용: 다른 부서 사용자도 부서A 도구 사용")
    conv = user_b.post("/conversations", json={"agent_id": agent["id"]}).json()
    r = user_b.post(f"/conversations/{conv['id']}/chat", json={"message": "오늘 알람 현황 알려줘"})
    check(alarm in [s["tool"] for s in r.json()["steps"]] and not r.json()["blocked_tools"], "개인 허용 후 실제 실행됨")
    admin.put(f"/users/{personas_ids['user_a2']}/tool-overrides/{alarm}", json={"effect": "deny"})
    check(alarm not in can(user_a2), "개인 차단: 같은 부서라도 사용 불가")
    perm = admin.get(f"/users/{personas_ids['user_a2']}/permissions").json()
    t = next(x for x in perm["tools"] if x["name"] == alarm)
    check(t["override"] == "deny" and t["denial_reason"] == "개인별 차단" and perm["agents"], "개인별 권한 조회 (도구·에이전트)")
    for who in ("user_a2", "user_b"):
        admin.put(f"/users/{personas_ids[who]}/tool-overrides/{alarm}", json={"effect": None})
    check(alarm in can(user_a2) and alarm not in can(user_b), "개인 설정 해제 → 부서 규칙으로 복귀")
    logs = admin.get("/audit-logs", params={"action": "tool_override.update"}).json()
    check(len(logs) >= 4, "개인별 권한 변경 감사 기록")

    # ---------- 자동 라우팅 ----------
    before = user_a2.get("/me").json()["tokens_today"]
    r = user_a2.post("/route", json={"message": "오늘 관제 알람 현황 요약해줘", "dry_run": True}).json()
    check(r["routed"] and r["agent"] and r["conversation_id"] is None and r["route_tokens"] > 0, f"미리보기: {r['agent'] and r['agent']['name']}")
    check(user_a2.get("/me").json()["tokens_today"] >= before + r["route_tokens"], "라우팅 판단 토큰이 사용량에 포함")

    r = user_a2.post("/route", json={"message": "오늘 관제 알람 현황 요약해줘"}).json()
    steps = [s["tool"] for s in r["chat"]["steps"]] if r["chat"] else []
    check(r["agent"] and alarm in steps, f"부서A 사용자: 알람 도구가 있는 에이전트로 라우팅·실행 ({r['agent'] and r['agent']['name']})")
    routed_conv = r["conversation_id"]
    check(any(c["id"] == routed_conv for c in user_a2.get("/conversations", params={"source": "route"}).json()),
          "라우팅 대화가 source=route 로 저장")
    r2 = user_a2.post(f"/conversations/{routed_conv}/chat", json={"message": "그중 오작동은 몇 건이야?"})
    check(r2.status_code == 200, "라우팅 대화에서 이어서 질문")

    r = user_b.post("/route", json={"message": "오늘 관제 알람 현황 요약해줘"}).json()
    leaked = r["chat"] and any("monitored_sites" in s["result"] for s in r["chat"]["steps"])
    check(not leaked, f"부서B 사용자: 알람 데이터 미노출 (선택: {r['agent'] and r['agent']['name']}, 사유: {r['reason'][:50]})")

    r = user_a2.post("/route", json={"message": "회사 규정상 보안사고는 몇 분 안에 신고해야 해?"}).json()
    check(r["agent"] and "30" in r["chat"]["reply"], f"규정 질문 라우팅: {r['agent'] and r['agent']['name']}")
    r = user_a2.post("/route", json={"message": "1+1?", "agent_id": agent["id"]}).json()
    check(not r["routed"] and r["agent"]["id"] == agent["id"] and r["chat"], "에이전트 지정 실행 (라우팅 생략)")
    check(user_b.post("/route", json={"message": "x", "agent_id": shared["id"] + 99999}).status_code == 404, "없는 에이전트 지정 → 404")

    # ---------- 스케줄 ----------
    r = user_a2.post("/schedules", json={"name": PREFIX + "규정", "prompt": "보안사고 신고 기한을 한 줄로 알려줘",
                                         "schedule_type": "interval", "interval_minutes": 1440})
    check(r.status_code == 201 and r.json()["next_run_local"] and r.json()["agent_name"] is None, "스케줄 생성 (자동 라우팅)")
    sched = r.json()
    check(user_a2.post("/schedules", json={"name": PREFIX + "x", "prompt": "x", "schedule_type": "daily"}).status_code == 422,
          "필수 값 없는 스케줄 → 422")
    run = user_a2.post(f"/schedules/{sched['id']}/run").json()
    check(run["status"] == "success" and run["agent_name"] and run["reply_preview"] and run["trigger"] == "manual",
          f"지금 실행: {run['status']} · {run['agent_name']}")
    admin_view = next(s for s in admin.get("/schedules", params={"all": True}).json() if s["id"] == sched["id"])
    admin_runs = admin.get(f"/schedules/{sched['id']}/runs").json()
    check(admin_view["prompt"] is None and admin_runs[0]["reply_preview"] is None and admin_runs[0]["status"] == "success",
          "관리자: 남의 스케줄 내용·결과 비공개 (상태만)")
    check(admin.patch(f"/schedules/{sched['id']}", json={"prompt": "x"}).status_code == 403
          and admin.patch(f"/schedules/{sched['id']}", json={"enabled": False}).status_code == 200,
          "관리자: 남의 스케줄은 사용/중지만 가능")
    check(user_b.get(f"/schedules/{sched['id']}/runs").status_code == 404 and user_b.post(f"/schedules/{sched['id']}/run").status_code == 404,
          "다른 사용자는 스케줄 조회·실행 불가")

    r = user_a2.post("/schedules", json={"name": PREFIX + "자동", "prompt": "1+1 은?", "agent_id": agent["id"],
                                         "schedule_type": "once",
                                         "run_at": (datetime.now() - timedelta(minutes=1)).astimezone().isoformat()})
    once = r.json()
    runs = []
    for _ in range(30):  # 실행기 주기(기본 15초) 안에 실행돼야 함
        runs = user_a2.get(f"/schedules/{once['id']}/runs").json()
        if runs and runs[0]["status"] != "running":
            break
        time.sleep(2)
    after = next(s for s in user_a2.get("/schedules").json() if s["id"] == once["id"])
    check(runs and runs[0]["trigger"] == "scheduler" and runs[0]["status"] == "success" and not after["enabled"],
          f"스케줄 실행기가 자동 실행 (한 번 실행 후 중지) — {runs and runs[0]['status']}")

    # ---------- 대시보드 ----------
    check(user_a.get("/dashboard").status_code == 403, "대시보드는 관리자만")
    d = admin.get("/dashboard", params={"days": 7}).json()
    check(len(d["daily"]) == 7 and d["kpis"]["routes_today"] > 0 and d["kpis"]["schedule_runs_today"] >= 2
          and d["routing"] and d["by_department"] and d["top_agents"], f"대시보드 집계 (KPI: {d['kpis']})")
finally:
    admin.patch("/settings", json={"daily_token_limit": orig_limit})
    admin.patch("/tool-policies/get_security_alarm_summary", json={"enabled": True, "allowed_departments": ["부서A"]})
    for who in ("user_a2", "user_b"):
        admin.put(f"/users/{personas_ids[who]}/tool-overrides/get_security_alarm_summary", json={"effect": None})
    cleanup(admin)
    check(not [u for u in admin.get("/users").json() if u["username"].startswith(PREFIX)], "테스트 데이터 정리")
