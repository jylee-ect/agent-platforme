"""백엔드 REST API 클라이언트."""
import json
import os
import threading

import requests

BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")

class _Identity(threading.local):
    """요청에 붙일 인증 헤더. Streamlit 은 접속한 사람마다 다른 스레드에서 화면 코드를 실행하므로, 스레드별로 따로 둔다
    (프로세스 전체가 하나를 같이 쓰면 여러 사람이 동시에 쓸 때 서로의 신원으로 요청이 나갈 수 있다)."""

    def __init__(self):
        self.headers: dict[str, str] = {}


_identity = _Identity()


class ApiError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def set_identity(username: str | None = None, api_key: str | None = None) -> None:
    """mock 모드는 아이디(X-User), api_key 모드는 키(X-API-Key)로 요청한다."""
    _identity.headers = {}
    if api_key:
        _identity.headers["X-API-Key"] = api_key
    elif username:
        _identity.headers["X-User"] = username


def _request(method: str, path: str, timeout: float = 30, raw: bool = False, **kwargs):
    headers = dict(_identity.headers)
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


def _stream(path: str, body: dict, timeout: float = 600):
    """SSE(text/event-stream) 이벤트를 하나씩 돌려준다. 시작 전 오류(403·409·429 등)는 ApiError."""
    try:
        resp = requests.post(f"{BACKEND_URL}{path}", json={**body, "stream": True}, headers=dict(_identity.headers),
                             stream=True, timeout=timeout)
    except requests.ConnectionError:
        raise ApiError(f"백엔드({BACKEND_URL})에 연결할 수 없습니다. 서버가 실행 중인지 확인하세요.")
    with resp:
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", resp.text)
            except ValueError:
                detail = resp.text
            raise ApiError(f"[{resp.status_code}] {detail}", resp.status_code)
        if not resp.headers.get("content-type", "").startswith("text/event-stream"):
            yield {"type": "done", **resp.json()}  # 남은 승인이 있어 이어서 실행하지 않은 경우 등
            return
        for line in resp.iter_lines(decode_unicode=True):
            if line and line.startswith("data: "):
                yield json.loads(line[6:])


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


# ---------- 멀티 에이전트 · 스케줄 · 웹훅 ----------

def orchestrate(message: str, orchestration_id: int | None = None):
    # 여러 에이전트를 차례로 실행하므로 타임아웃을 넉넉히 둔다
    return _request("POST", "/orchestrate", json={"message": message, "orchestration_id": orchestration_id}, timeout=600)


def orchestrate_stream(message: str, orchestration_id: int | None = None):
    return _stream("/orchestrate", {"message": message, "orchestration_id": orchestration_id})


def list_orchestrations(limit: int = 30):
    return _request("GET", "/orchestrations", params={"limit": limit})


def get_orchestration(orchestration_id: int):
    return _request("GET", f"/orchestrations/{orchestration_id}")


def delete_orchestration(orchestration_id: int):
    return _request("DELETE", f"/orchestrations/{orchestration_id}")


def list_webhooks(all_users: bool = False):
    return _request("GET", "/webhooks", params={"all": all_users})


def create_webhook(data: dict):
    return _request("POST", "/webhooks", json=data)


def update_webhook(webhook_id: int, data: dict):
    return _request("PATCH", f"/webhooks/{webhook_id}", json=data)


def delete_webhook(webhook_id: int):
    return _request("DELETE", f"/webhooks/{webhook_id}")


def rotate_webhook_token(webhook_id: int):
    return _request("POST", f"/webhooks/{webhook_id}/rotate-token")


def test_webhook(webhook_id: int, payload: dict):
    return _request("POST", f"/webhooks/{webhook_id}/test", json={"payload": payload}, timeout=600)


def webhook_events(webhook_id: int):
    return _request("GET", f"/webhooks/{webhook_id}/events")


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


def chat_stream(conversation_id: int, message: str):
    return _stream(f"/conversations/{conversation_id}/chat", {"message": message}, timeout=300)


def pending_approvals(conversation_id: int):
    return _request("GET", f"/conversations/{conversation_id}/approvals")


def decide_approval_stream(conversation_id: int, approval_id: int, approve: bool):
    """승인·거부. 남은 승인이 없으면 이어서 실행한 결과가 스트리밍으로 온다."""
    return _stream(f"/conversations/{conversation_id}/approvals/{approval_id}",
                   {"decision": "approve" if approve else "reject"}, timeout=300)


# ---------- 실행 추적 · 피드백 ----------

def list_files(conversation_id: int | None = None, orchestration_id: int | None = None):
    return _request("GET", "/files", params={"conversation_id": conversation_id, "orchestration_id": orchestration_id})


def download_file(file_id: int) -> bytes:
    """에이전트가 만든 Word·Excel 파일 (본인 것만)."""
    try:
        resp = requests.get(f"{BACKEND_URL}/files/{file_id}", headers=dict(_identity.headers), timeout=60)
    except requests.ConnectionError:
        raise ApiError(f"백엔드({BACKEND_URL})에 연결할 수 없습니다.")
    if resp.status_code >= 400:
        raise ApiError(f"[{resp.status_code}] 파일을 내려받을 수 없습니다", resp.status_code)
    return resp.content


def get_run(run_id: int):
    return _request("GET", f"/runs/{run_id}")


def send_feedback(run_id: int, rating: int, comment: str | None = None):
    return _request("POST", f"/runs/{run_id}/feedback", json={"rating": rating, "comment": comment})


def list_feedback(**params):
    return _request("GET", "/feedback", params=params)


# ---------- 문서 (데이터 플랫폼) ----------

DATA_PORTAL_URL = os.getenv("DATA_PORTAL_URL", "http://127.0.0.1:9203/portal")


def doc_collections():
    # 플랫폼은 문서를 저장하지 않는다. 백엔드가 내 신원으로 데이터 플랫폼에 물어 컬렉션 목록만 돌려준다
    return _request("GET", "/doc-collections")


# ---------- MOCK 데이터 플랫폼 시험 콘솔 (백엔드를 거치지 않고 MOCK 데이터 플랫폼을 직접 호출) ----------

DATA_PLATFORM_URL = os.getenv("DATA_PLATFORM_URL", "http://127.0.0.1:9203").rstrip("/")


def _dp(method: str, path: str, dp_user: str | None = None, timeout: float = 30, **kwargs):
    headers = {"X-DP-User": dp_user} if dp_user else {}  # 데이터 플랫폼 자체 로그인 (MOCK 포털과 같음)
    try:
        resp = requests.request(method, f"{DATA_PLATFORM_URL}{path}", headers=headers, timeout=timeout, **kwargs)
    except requests.ConnectionError:
        raise ApiError(f"MOCK 데이터 플랫폼({DATA_PLATFORM_URL})에 연결할 수 없습니다. "
                       "mock_systems\\run_mock_systems.py 가 실행 중인지 확인하세요.")
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail", resp.text)
        except ValueError:
            detail = resp.text
        if isinstance(detail, dict):
            detail = detail.get("reason") or detail
        raise ApiError(f"[{resp.status_code}] {detail}", resp.status_code)
    return resp.json() if resp.content else None


def dp_overview():
    return _dp("GET", "/")


def dp_catalog():
    return _dp("GET", "/console/catalog")


def dp_call(user: str, service: str, path: str, params: dict | None = None):
    """고른 사용자 신원으로 서비스 호출 (서명은 데이터 플랫폼이 직접). 결과: {status, body, elapsed_ms}"""
    return _dp("POST", "/console/call", json={"user": user, "service": service, "path": path, "params": params or {}})


def dp_iam():
    return _dp("GET", "/console/iam")


def dp_save_iam(users: dict, grants: list[dict]):
    return _dp("PUT", "/console/iam", json={"users": users, "grants": grants})


def dp_reset_iam():
    return _dp("POST", "/console/iam/reset")


def dp_raw():
    return _dp("GET", "/console/raw")


def dp_decisions(**params):
    return _dp("GET", "/audit/decisions", params={k: v for k, v in params.items() if v})


def dp_clear_decisions():
    return _dp("DELETE", "/audit/decisions")


def dp_portal_me(dp_user: str):
    return _dp("GET", "/portal/api/me", dp_user=dp_user)


def dp_upload(dp_user: str, collection: str, title: str, classification: str, departments: str, filename: str,
              data: bytes):
    return _dp("POST", "/portal/api/upload", dp_user=dp_user, timeout=120,
               data={"collection": collection, "title": title, "classification": classification,
                     "departments": departments}, files={"file": (filename, data)})


def dp_delete_doc(dp_user: str, doc_id: str):
    return _dp("DELETE", f"/portal/api/docs/{doc_id}", dp_user=dp_user)


# ---------- 거버넌스 ----------

def audit_logs(**params):
    return _request("GET", "/audit-logs", params={k: v for k, v in params.items() if v not in (None, "")})


def usage(days: int = 1):
    return _request("GET", "/usage", params={"days": days})


def tool_policies():
    return _request("GET", "/tool-policies")


def update_tool_policy(name: str, data: dict):
    return _request("PATCH", f"/tool-policies/{name}", json=data)


def list_connectors():
    return _request("GET", "/connectors")


def create_connector(data: dict):
    return _request("POST", "/connectors", json=data, timeout=60)


def update_connector(connector_id: int, data: dict):
    return _request("PATCH", f"/connectors/{connector_id}", json=data, timeout=60)


def sync_connector(connector_id: int):
    return _request("POST", f"/connectors/{connector_id}/sync", timeout=60)


def approve_connector(connector_id: int, note: str | None = None):
    return _request("POST", f"/connectors/{connector_id}/approve", json={"note": note})


def reject_connector(connector_id: int, note: str | None = None):
    return _request("POST", f"/connectors/{connector_id}/reject", json={"note": note})


def review_connector_tools(connector_id: int, approve: list[str], reject: list[str]):
    return _request("POST", f"/connectors/{connector_id}/tools/review", json={"approve": approve, "reject": reject})


def allowed_hosts():
    return _request("GET", "/connectors/allowed-hosts")["hosts"]


def set_allowed_hosts(hosts: list[str]):
    return _request("PUT", "/connectors/allowed-hosts", json={"hosts": hosts})["hosts"]


def apply_connector_defaults(connector_id: int):
    return _request("POST", f"/connectors/{connector_id}/apply-defaults")


def delete_connector(connector_id: int):
    return _request("DELETE", f"/connectors/{connector_id}")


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
