"""백엔드 REST API 클라이언트."""
import os

import requests

BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")

_headers: dict[str, str] = {}


class ApiError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def set_identity(username: str | None = None, api_key: str | None = None) -> None:
    """mock 모드는 아이디(X-User), api_key 모드는 키(X-API-Key)로 요청한다."""
    _headers.clear()
    if api_key:
        _headers["X-API-Key"] = api_key
    elif username:
        _headers["X-User"] = username


def _request(method: str, path: str, timeout: float = 30, raw: bool = False, **kwargs):
    headers = dict(_headers)
    try:
        resp = requests.request(method, f"{BACKEND_URL}{path}", timeout=timeout, headers=headers, **kwargs)
    except requests.ConnectionError:
        raise ApiError(f"백엔드({BACKEND_URL})에 연결할 수 없습니다. 서버가 실행 중인지 확인하세요.")
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail", resp.text)
        except ValueError:
            detail = resp.text
        raise ApiError(f"[{resp.status_code}] {detail}", resp.status_code)
    if raw:
        return resp.text
    return resp.json() if resp.content else None


def health():
    return _request("GET", "/health", timeout=5)


# ---------- 사용자 ----------

def personas():
    return _request("GET", "/auth/personas", timeout=5)


def me():
    return _request("GET", "/me")


def departments():
    return _request("GET", "/departments")


def directory():
    return _request("GET", "/directory")


# ---------- 자동 라우팅 · 스케줄 ----------

def route(message: str, agent_id: int | None = None, dry_run: bool = False):
    return _request("POST", "/route", json={"message": message, "agent_id": agent_id, "dry_run": dry_run}, timeout=300)


def list_schedules(all_users: bool = False):
    return _request("GET", "/schedules", params={"all": all_users})


def create_schedule(data: dict):
    return _request("POST", "/schedules", json=data)


def update_schedule(schedule_id: int, data: dict):
    return _request("PATCH", f"/schedules/{schedule_id}", json=data)


def delete_schedule(schedule_id: int):
    return _request("DELETE", f"/schedules/{schedule_id}")


def run_schedule(schedule_id: int):
    return _request("POST", f"/schedules/{schedule_id}/run", timeout=300)


def schedule_runs(schedule_id: int):
    return _request("GET", f"/schedules/{schedule_id}/runs")


def list_users():
    return _request("GET", "/users")


def create_user(data: dict):
    return _request("POST", "/users", json=data)


def update_user(user_id: int, data: dict):
    return _request("PATCH", f"/users/{user_id}", json=data)


def rotate_key(user_id: int):
    return _request("POST", f"/users/{user_id}/rotate-key")


# ---------- 에이전트 ----------

def list_tools():
    return _request("GET", "/tools")


def list_agents(q: str | None = None, mine: bool = False):
    params = {"mine": mine}
    if q:
        params["q"] = q
    return _request("GET", "/agents", params=params)


def create_agent(data: dict):
    return _request("POST", "/agents", json=data)


def update_agent(agent_id: int, data: dict):
    return _request("PATCH", f"/agents/{agent_id}", json=data)


def delete_agent(agent_id: int):
    return _request("DELETE", f"/agents/{agent_id}")


# ---------- 대화 ----------

def list_conversations(agent_id: int | None = None, source: str | None = None, limit: int = 100):
    params = {k: v for k, v in {"agent_id": agent_id, "source": source, "limit": limit}.items() if v is not None}
    return _request("GET", "/conversations", params=params)


def create_conversation(agent_id: int):
    return _request("POST", "/conversations", json={"agent_id": agent_id})


def delete_conversation(conversation_id: int):
    return _request("DELETE", f"/conversations/{conversation_id}")


def list_messages(conversation_id: int):
    return _request("GET", f"/conversations/{conversation_id}/messages")


def chat(conversation_id: int, message: str):
    # 도구를 여러 번 호출하면 오래 걸릴 수 있어 타임아웃을 넉넉히 둔다
    return _request("POST", f"/conversations/{conversation_id}/chat", json={"message": message}, timeout=300)


# ---------- 표준 문서 ----------

def llms_txt():
    return _request("GET", "/knowledge/llms.txt", raw=True)


def list_docs():
    return _request("GET", "/knowledge/docs")


def get_doc(doc_id: str):
    return _request("GET", f"/knowledge/docs/{doc_id}")


def search_docs(q: str):
    return _request("GET", "/knowledge/search", params={"q": q})


# ---------- 거버넌스 ----------

def audit_logs(**params):
    return _request("GET", "/audit-logs", params={k: v for k, v in params.items() if v not in (None, "")})


def usage(days: int = 1):
    return _request("GET", "/usage", params={"days": days})


def tool_policies():
    return _request("GET", "/tool-policies")


def update_tool_policy(name: str, data: dict):
    return _request("PATCH", f"/tool-policies/{name}", json=data)


def user_permissions(user_id: int):
    return _request("GET", f"/users/{user_id}/permissions")


def set_tool_override(user_id: int, tool_name: str, effect: str | None):
    return _request("PUT", f"/users/{user_id}/tool-overrides/{tool_name}", json={"effect": effect})


def dashboard(days: int = 14):
    return _request("GET", "/dashboard", params={"days": days})


def get_settings():
    return _request("GET", "/settings")


def update_settings(data: dict):
    return _request("PATCH", "/settings", json=data)
