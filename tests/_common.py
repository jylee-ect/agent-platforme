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


def cleanup(admin: Client):
    for s in admin.get("/schedules", params={"all": True}).json():
        if s["name"].startswith(PREFIX):
            admin.delete(f"/schedules/{s['id']}")
    for a in admin.get("/agents").json():
        if a["name"].startswith(PREFIX):
            admin.delete(f"/agents/{a['id']}")
    for u in admin.get("/users").json():
        if u["username"].startswith(PREFIX):
            # 에이전트를 지우면 대화도 함께 지워지므로, 그 다음 사용자 삭제가 가능하다
            admin.delete(f"/users/{u['id']}")
