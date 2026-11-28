import os
import sys
import time
from pathlib import Path

import requests

B = os.getenv("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
ROOT = Path(__file__).resolve().parent.parent
PREFIX = "zz_test_"  # 테스트가 만드는 사용자·에이전트 이름 접두어 (시작·종료 시 정리)


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


def wait_backend():
    for _ in range(60):
        try:
            requests.get(f"{B}/health", timeout=2)
            break
        except requests.ConnectionError:
            time.sleep(0.5)
    else:
        check(False, f"백엔드 연결 ({B})")
    check(requests.get(f"{B}/health").json().get("auth_mode") == "mock", "백엔드 AUTH_MODE=mock")


class Client:
    """mock 모드 사용자. X-User 헤더로 요청한다."""

    def __init__(self, username: str):
        self.username = username
        self.h = {"X-User": username}

    def get(self, path, **kw):
        return requests.get(f"{B}{path}", headers=self.h, timeout=300, **kw)

    def post(self, path, **kw):
        return requests.post(f"{B}{path}", headers=self.h, timeout=300, **kw)

    def patch(self, path, **kw):
        return requests.patch(f"{B}{path}", headers=self.h, timeout=300, **kw)

    def put(self, path, **kw):
        return requests.put(f"{B}{path}", headers=self.h, timeout=300, **kw)

    def delete(self, path, **kw):
        return requests.delete(f"{B}{path}", headers=self.h, timeout=300, **kw)


def register_connector(admin: Client, body: dict) -> dict:
    """커넥터 등록 요청(admin) → 다른 관리자(admin2) 승인 (2인 통제). 승인된 커넥터 정보를 돌려준다."""
    r = admin.post("/connectors", json=body)
    if r.status_code != 201:
        return r.json()
    return Client("admin2").post(f"/connectors/{r.json()['id']}/approve", json={"note": "테스트"}).json()


def publish_agent(owner: Client, agent_id: int) -> dict:
    """에이전트 MCP 공개: 소유자가 요청 → 요청자가 아닌 관리자가 승인. 승인된 에이전트 정보를 돌려준다."""
    owner.post(f"/agents/{agent_id}/mcp/request")
    approver = Client("admin2" if owner.username == "admin" else "admin")
    return approver.post(f"/agents/{agent_id}/mcp/approve", json={}).json()


def cleanup(admin: Client):
    r = admin.get("/connectors")
    for c in r.json() if r.status_code == 200 else []:
        if c["name"].startswith(PREFIX):
            admin.delete(f"/connectors/{c['id']}")
    for s in admin.get("/schedules", params={"all": True}).json():
        if s["name"].startswith(PREFIX):
            admin.delete(f"/schedules/{s['id']}")
    for h in admin.get("/webhooks", params={"all": True}).json():
        if h["name"].startswith(PREFIX):
            admin.delete(f"/webhooks/{h['id']}")
    for a in admin.get("/agents").json():
        if a["name"].startswith(PREFIX):
            admin.delete(f"/agents/{a['id']}")
    for u in admin.get("/users").json():
        if u["username"].startswith(PREFIX):
            # 에이전트를 지우면 대화도 함께 지워지므로, 그 다음 사용자 삭제가 가능하다
            admin.delete(f"/users/{u['id']}")
