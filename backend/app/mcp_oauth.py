"""MCP 커넥터용 OAuth 2.1 인가 서버 (플랫폼 내장).

Claude(claude.ai·Desktop 커넥터)처럼 사용자마다 로그인하는 MCP 클라이언트를 위한 것이다. 흐름:
  클라이언트 ─ /register (동적 등록, RFC 7591) ─ /authorize (PKCE S256)
      → provider.authorize() 가 로그인·동의 화면(/mcp-auth/login)으로 보냄 → 사용자 확인 → 인가 코드(1회용, 5분)
      → /token 에서 코드 + code_verifier 교환 → access(1시간) + refresh(30일, 쓸 때마다 교체, 로그인 후 최대 90일)
/register·/authorize·/token·/revoke 와 메타데이터(/.well-known/*)는 SDK 가 만들고, 이 모듈은 저장·판단만 한다.

보안 규칙
- 돌아갈 주소(redirect_uri)는 허용 목록만 등록받는다 (Claude 콜백 + 로컬 주소). 남의 주소로 코드를 빼돌리는 동의 피싱 방지
- 코드·refresh 는 한 번만 교환된다 (행 잠금 + 삭제 건수 확인). 이미 쓴 값이 다시 오면 그 로그인 묶음(family) 전체를 폐기
- 로그인 방식: AUTH_MODE=mock 이고 MCP_PUBLIC_URL 이 로컬 주소이고 요청도 이 PC(루프백)에서 왔을 때만 '사용자 선택',
  그 외에는 플랫폼 API 키. SSO 도입 시 이 화면을 회사 로그인으로 바꾸거나 인가 서버를 IdP 로 둔다
- 사용자 비활성화·삭제·API 키 재발급 시 그 사용자의 토큰을 모두 폐기한다 (governance_store.revoke_user_grants)
- 플랫폼 API 키(ap_...)도 Bearer 토큰으로 받는다 (Claude Code `--header`, 스크립트)
- 토큰·코드 원문은 저장하지 않고 SHA-256 해시만 둔다. DB 작업은 스레드에서 해 이벤트 루프를 막지 않는다
"""
import hashlib
import html
import secrets
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

import anyio
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from mcp.server.auth.provider import (AccessToken, AuthorizationCode, AuthorizationParams, AuthorizeError, RefreshToken,
                                      RegistrationError, TokenError, construct_redirect_uri)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import audit
from .config import (AUTH_MODE, MCP_PUBLIC_URL, OAUTH_ACCESS_TTL, OAUTH_ALLOWED_REDIRECTS, OAUTH_FAMILY_MAX,
                     OAUTH_REFRESH_TTL, OAUTH_REGISTER_PER_HOUR)
from .context import client_ip
from .db import OAuthClient, OAuthGrant, SessionLocal, User
from .policy import can_use_mcp
from .security import hash_api_key

SCOPE = "agents"  # 에이전트 사용 (MCP 도구 전체). 세부 권한은 플랫폼 정책이 요청마다 판단
CODE_TTL, PENDING_TTL = 300, 600
USED_TTL = 24 * 3600  # 이미 쓴 코드 표식(code_used)을 남겨 두는 시간 (재사용 탐지)
REUSE_GRACE = 10  # 같은 클라이언트가 이 시간(초) 안에 같은 refresh 를 다시 보내면 재시도로 보고 폐기하지 않는다
REGISTER_GLOBAL_PER_HOUR = 2000  # 전체 등록 상한 (Claude 콜백 등록은 IP 제한 대신 이것만)
API_KEY_CLIENT = "platform-api-key"  # 플랫폼 API 키를 Bearer 로 쓴 경우의 client_id 표시
PLAYGROUND_CLIENT = "portal-playground"  # 포털 플레이그라운드가 쓰는 내부 클라이언트 (승인 전인 내 에이전트도 시험 가능)
PLAYGROUND_TTL = 600
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
ALLOWED_REDIRECTS = {u.strip() for u in OAUTH_ALLOWED_REDIRECTS.split(",") if u.strip()}
_registrations: dict[str, deque] = defaultdict(deque)


def _key_mark(user: User) -> str:
    """토큰을 그 사용자의 '현재 API 키'에 묶는 표식. 키를 재발급하면 이전 표식의 토큰은 모두 무효가 된다
    (토큰 행 삭제와 별개로 확인 — 재발급과 갱신이 동시에 일어나도 새로 발급된 토큰이 살아남지 않게)."""
    return user.api_key_hash[:16]


def _h(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def normalize_url(url: str) -> str:
    """비교용 URL 정규화: 소문자 scheme·host, 기본 포트 생략, 끝 '/' 제거."""
    p = urlparse(url.strip())
    scheme, host = p.scheme.lower(), (p.hostname or "").lower()
    host = f"[{host}]" if ":" in host else host
    port = p.port if p.port not in (None, {"https": 443, "http": 80}.get(scheme)) else None
    return f"{scheme}://{host}{f':{port}' if port else ''}{p.path.rstrip('/')}"


def resource_url() -> str:
    """이 MCP 서버의 리소스 식별자 (RFC 8707·9728). 토큰은 이 값으로 묶인다."""
    return f"{MCP_PUBLIC_URL}/mcp"


def public_url_is_local() -> bool:
    return urlparse(MCP_PUBLIC_URL).hostname in LOOPBACK


def mock_login_allowed(request: Request | None = None) -> bool:
    # 외부에 공개된 주소에서 '아이디만 고르는 로그인'을 열면 누구나 관리자가 될 수 있다
    # → mock 모드 + 로컬 공개 주소 + 실제 요청도 이 PC 에서 온 경우만
    if AUTH_MODE != "mock" or not public_url_is_local():
        return False
    return request is None or (request.client is not None and request.client.host in LOOPBACK)


def redirect_allowed(uri: str) -> bool:
    p = urlparse(uri)
    if p.username or p.password or p.fragment:  # https://claude.ai@evil.example/... 같은 눈속임
        return False
    if p.scheme == "http" and p.hostname in LOOPBACK:  # Claude Code·로컬 도구 (포트는 매번 바뀜)
        return True
    return uri in ALLOWED_REDIRECTS


def _too_many(bucket: dict[str, deque], key: str, limit: int, window: float) -> bool:
    now, q = time.monotonic(), bucket[key]
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        return True
    q.append(now)
    for k in [k for k, v in bucket.items() if not v]:  # 빈 버킷 정리
        del bucket[k]
    return False


def _purge(s: Session) -> None:
    s.execute(delete(OAuthGrant).where(OAuthGrant.expires_at < time.time()))


def _grant(s: Session, kind: str, value: str, client_id: str | None = None) -> OAuthGrant | None:
    stmt = select(OAuthGrant).where(OAuthGrant.kind == kind, OAuthGrant.token_hash == _h(value))
    if client_id is not None:
        stmt = stmt.where(OAuthGrant.client_id == client_id)
    row = s.scalar(stmt)
    return row if row is not None and row.expires_at >= time.time() else None


def _redeem(s: Session, kind: str, value: str, client_id: str) -> OAuthGrant | None:
    """1회용 값(code·refresh)을 꺼내며 지운다. 동시에 두 번 와도 한쪽만 성공한다 (행 잠금 + 삭제 건수)."""
    row = s.scalar(select(OAuthGrant).where(OAuthGrant.kind == kind, OAuthGrant.token_hash == _h(value),
                                            OAuthGrant.client_id == client_id).with_for_update())
    if row is None or row.expires_at < time.time():
        return None
    # id 만으로 지우면 SQLite 가 재사용한 행 번호(다른 행)를 지울 수 있다 → 종류·해시까지 맞춘다
    if s.execute(delete(OAuthGrant).where(OAuthGrant.id == row.id, OAuthGrant.kind == kind,
                                          OAuthGrant.token_hash == row.token_hash)).rowcount != 1:
        return None
    s.expunge(row)  # 지운 행의 값은 그대로 쓴다
    return row


def _revoke_family(s: Session, family_id: str | None, reason: str, user_id: int | None) -> None:
    if family_id:
        s.execute(delete(OAuthGrant).where(OAuthGrant.family_id == family_id,
                                           OAuthGrant.kind.in_(("access", "refresh"))))
    audit.record(s, s.get(User, user_id) if user_id else None, "oauth.token_reuse", target_type="oauth_family",
                 target_id=family_id, outcome="denied", commit=False, detail={"reason": reason})


def _active_user(s: Session, user_id: int | None, row: OAuthGrant | None = None) -> User | None:
    """활성 사용자이고, 행이 주어지면 그 행이 지금 API 키로 발급된 것인지까지 확인한다."""
    user = s.get(User, user_id) if user_id else None
    if user is None or not user.is_active or not can_use_mcp(user):  # MCP 사용 허용이 꺼지면 기존 토큰도 즉시 무효
        return None
    if row is not None and (row.params or {}).get("key") not in (None, _key_mark(user)):
        return None
    return user


def issue_playground_token(s: Session, user: User) -> str:
    """포털 플레이그라운드가 실제 MCP 경로(/mcp, Bearer 인증)를 그대로 타도록 짧은 접근 토큰을 발급한다.
    갱신 토큰은 없고 PLAYGROUND_TTL 초 뒤 만료. 같은 사용자의 이전 플레이그라운드 토큰은 지운다. commit 은 호출한 쪽이."""
    s.execute(delete(OAuthGrant).where(OAuthGrant.client_id == PLAYGROUND_CLIENT, OAuthGrant.user_id == user.id))
    token, now = "mcp_at_" + secrets.token_urlsafe(32), time.time()
    s.add(OAuthGrant(kind="access", token_hash=_h(token), family_id=secrets.token_hex(16), client_id=PLAYGROUND_CLIENT,
                     user_id=user.id, scopes=[SCOPE], resource=resource_url(),
                     params={"started": now, "key": _key_mark(user)}, expires_at=now + PLAYGROUND_TTL))
    return token


def _issue(s: Session, client_id: str, user: User, scopes: list[str], resource: str | None, family: str,
           started: float) -> OAuthToken:
    access, refresh, now = "mcp_at_" + secrets.token_urlsafe(32), "mcp_rt_" + secrets.token_urlsafe(32), time.time()
    common = {"family_id": family, "client_id": client_id, "user_id": user.id, "scopes": scopes,
              "resource": resource or resource_url(), "params": {"started": started, "key": _key_mark(user)}}
    s.add_all([OAuthGrant(kind="access", token_hash=_h(access), expires_at=now + OAUTH_ACCESS_TTL, **common),
               OAuthGrant(kind="refresh", token_hash=_h(refresh),
                          expires_at=min(now + OAUTH_REFRESH_TTL, started + OAUTH_FAMILY_MAX), **common)])
    return OAuthToken(access_token=access, expires_in=OAUTH_ACCESS_TTL, scope=" ".join(scopes), refresh_token=refresh)


class PlatformOAuthProvider:
    """SDK OAuthAuthorizationServerProvider 구현. 각 메서드는 DB 작업을 스레드에서 한다."""

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        def work():
            with SessionLocal() as s:
                row = s.get(OAuthClient, client_id)
                return OAuthClientInformationFull.model_validate(row.info) if row else None
        return await anyio.to_thread.run_sync(work)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        bad = [str(u) for u in client_info.redirect_uris or [] if not redirect_allowed(str(u))]
        if bad:
            raise RegistrationError(error="invalid_redirect_uri",
                                    error_description=f"허용되지 않은 돌아갈 주소입니다: {', '.join(bad)}")
        # Claude 커넥터는 Anthropic 공용 IP 에서 등록하므로 IP 별 제한을 걸면 회사 전체가 한도를 나눠 쓰게 된다
        # → Claude 콜백만 쓰는 등록은 전체 상한만, 그 외(로컬 등)는 IP 별 제한도
        claude_only = all(str(u) in ALLOWED_REDIRECTS for u in client_info.redirect_uris or [])
        if _too_many(_registrations, "*", REGISTER_GLOBAL_PER_HOUR, 3600) or (
                not claude_only and _too_many(_registrations, client_ip.get() or "-", OAUTH_REGISTER_PER_HOUR, 3600)):
            raise RegistrationError(error="invalid_client_metadata", error_description="등록 요청이 너무 많습니다. 잠시 후 다시 시도하세요")

        def work():
            with SessionLocal() as s:
                _purge(s)
                s.add(OAuthClient(client_id=client_info.client_id, client_name=(client_info.client_name or "")[:200] or None,
                                  info=client_info.model_dump(mode="json")))
                audit.record(s, None, "oauth.register", target_type="oauth_client", target_id=client_info.client_id,
                             detail={"client_name": client_info.client_name,
                                     "redirect_uris": [str(u) for u in client_info.redirect_uris or []]})
        await anyio.to_thread.run_sync(work)

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if params.resource and normalize_url(params.resource) != normalize_url(resource_url()):
            raise AuthorizeError(error="invalid_target", error_description=f"이 서버의 리소스가 아닙니다 ({resource_url()})")
        if params.scopes and not set(params.scopes) <= {SCOPE}:
            raise AuthorizeError(error="invalid_scope", error_description=f"지원 범위: {SCOPE}")
        request_id = secrets.token_urlsafe(32)

        def work():
            with SessionLocal() as s:
                _purge(s)
                s.add(OAuthGrant(kind="pending", token_hash=_h(request_id), client_id=client.client_id, scopes=[SCOPE],
                                 resource=resource_url(), expires_at=time.time() + PENDING_TTL,
                                 params={"redirect_uri": str(params.redirect_uri), "state": params.state,
                                         "explicit": params.redirect_uri_provided_explicitly,
                                         "code_challenge": params.code_challenge}))
                s.commit()
        await anyio.to_thread.run_sync(work)
        return f"{MCP_PUBLIC_URL}/mcp-auth/login?request={request_id}"

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str):
        def work():
            with SessionLocal() as s:
                row = _grant(s, "code", authorization_code, client.client_id)
                if row is None:
                    used = _grant(s, "code_used", authorization_code, client.client_id)
                    if used is not None:  # 이미 교환한 코드가 다시 옴 → 그 코드로 받은 토큰 폐기 (RFC 6749 §4.1.2)
                        _revoke_family(s, used.family_id, "authorization_code_reuse", used.user_id)
                        s.commit()
                    return None
                p = row.params or {}
                return AuthorizationCode(code=authorization_code, scopes=row.scopes, expires_at=row.expires_at,
                                         client_id=row.client_id, code_challenge=p["code_challenge"],
                                         redirect_uri=p["redirect_uri"], redirect_uri_provided_explicitly=p["explicit"],
                                         resource=row.resource, subject=str(row.user_id))
        return await anyio.to_thread.run_sync(work)

    async def exchange_authorization_code(self, client: OAuthClientInformationFull,
                                          authorization_code: AuthorizationCode) -> OAuthToken:
        def work():
            with SessionLocal() as s:
                row = _redeem(s, "code", authorization_code.code, client.client_id)
                if row is None:
                    raise TokenError(error="invalid_grant", error_description="없거나 이미 사용한 인가 코드입니다")
                user, family = _active_user(s, row.user_id, row), secrets.token_hex(16)
                if user is None:
                    s.commit()
                    raise TokenError(error="invalid_grant", error_description="비활성화된 사용자입니다")
                s.add(OAuthGrant(kind="code_used", token_hash=row.token_hash, family_id=family, client_id=row.client_id,
                                 user_id=user.id, expires_at=time.time() + USED_TTL))
                token = _issue(s, client.client_id, user, row.scopes, row.resource, family, time.time())
                audit.record(s, user, "oauth.token", target_type="oauth_client", target_id=client.client_id,
                             detail={"grant": "authorization_code"})
                return token
        return await anyio.to_thread.run_sync(work)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        def work():
            with SessionLocal() as s:
                row = _grant(s, "refresh", refresh_token, client.client_id)
                if row is None:
                    used = _grant(s, "rt_used", refresh_token, client.client_id)
                    if used is not None and (time.time() - (used.params or {}).get("used_at", 0)) > REUSE_GRACE:
                        # 교체된 refresh 가 다시 옴 = 유출 의심 → 그 로그인의 토큰 전부 폐기
                        # (방금 교체한 직후의 재시도·동시 요청은 폐기하지 않고 거부만 한다)
                        _revoke_family(s, used.family_id, "refresh_token_reuse", used.user_id)
                        s.commit()
                    return None
                if _active_user(s, row.user_id, row) is None:
                    return None
                return RefreshToken(token=refresh_token, client_id=row.client_id, scopes=row.scopes,
                                    expires_at=int(row.expires_at), resource=row.resource, subject=str(row.user_id))
        return await anyio.to_thread.run_sync(work)

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token: RefreshToken,
                                     scopes: list[str]) -> OAuthToken:
        def work():
            with SessionLocal() as s:
                row = _redeem(s, "refresh", refresh_token.token, client.client_id)
                if row is None:
                    raise TokenError(error="invalid_grant", error_description="없거나 이미 사용한 refresh token 입니다")
                if scopes and not set(scopes) <= set(row.scopes):
                    raise TokenError(error="invalid_scope", error_description="처음 허용한 범위를 넘을 수 없습니다")
                started = (row.params or {}).get("started", time.time())
                user = _active_user(s, row.user_id, row)
                # 교체(rotation): 같은 로그인의 이전 access 를 지우고, 쓴 refresh 는 재사용 탐지용 표식으로 남긴다
                s.execute(delete(OAuthGrant).where(OAuthGrant.family_id == row.family_id, OAuthGrant.kind == "access"))
                s.add(OAuthGrant(kind="rt_used", token_hash=row.token_hash, family_id=row.family_id,
                                 client_id=row.client_id, user_id=row.user_id, expires_at=row.expires_at,
                                 params={"used_at": time.time()}))
                if user is None or time.time() - started > OAUTH_FAMILY_MAX:
                    s.commit()
                    raise TokenError(error="invalid_grant", error_description="다시 로그인하세요 (비활성 사용자 또는 로그인 기간 만료)")
                token = _issue(s, client.client_id, user, scopes or row.scopes, row.resource, row.family_id, started)
                audit.record(s, user, "oauth.token", target_type="oauth_client", target_id=client.client_id,
                             detail={"grant": "refresh_token"})
                return token
        return await anyio.to_thread.run_sync(work)

    async def load_access_token(self, token: str) -> AccessToken | None:
        def work():
            with SessionLocal() as s:
                if token.startswith("ap_"):
                    # 플랫폼 API 키를 그대로 Bearer 로 쓴 경우 (사용자별 키, 관리자 → 사용자 화면에서 발급)
                    user = s.scalar(select(User).where(User.api_key_hash == hash_api_key(token)))
                    if user is None or not user.is_active or not can_use_mcp(user):
                        return None
                    return AccessToken(token=token, client_id=API_KEY_CLIENT, scopes=[SCOPE], resource=resource_url(),
                                       subject=str(user.id))
                row = _grant(s, "access", token)
                if row is None or _active_user(s, row.user_id, row) is None:
                    return None
                return AccessToken(token=token, client_id=row.client_id, scopes=row.scopes,
                                   expires_at=int(row.expires_at), resource=row.resource, subject=str(row.user_id))
        return await anyio.to_thread.run_sync(work)

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        def work():
            with SessionLocal() as s:
                row = s.scalar(select(OAuthGrant).where(OAuthGrant.kind.in_(("access", "refresh")),
                                                       OAuthGrant.token_hash == _h(token.token)))
                if row is not None:
                    s.execute(delete(OAuthGrant).where(OAuthGrant.family_id == row.family_id))
                    s.commit()
        await anyio.to_thread.run_sync(work)


# ---------- 로그인·동의 화면 (provider.authorize 가 보내는 곳) ----------

router = APIRouter(tags=["mcp-oauth"], include_in_schema=False)

PAGE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>에이전트 플랫폼 로그인</title><style>
body{{font-family:system-ui,'Malgun Gothic',sans-serif;background:#f4f6f9;margin:0;color:#1d2330}}
main{{max-width:480px;margin:48px auto;background:#fff;border:1px solid #dde1e7;border-radius:10px;padding:22px 26px}}
h1{{font-size:18px;margin:0 0 6px}} p{{font-size:14px;line-height:1.55}} .muted{{color:#667}} .err{{color:#b23b3b}}
label{{display:block;font-size:13px;margin:14px 0 4px}} select,input{{width:100%;padding:8px;font-size:14px;box-sizing:border-box}}
.row{{display:flex;gap:10px;margin-top:18px}} button{{flex:1;padding:10px;border:0;border-radius:6px;font-size:14px;cursor:pointer}}
.ok{{background:#1f3a5f;color:#fff}} .no{{background:#e6e8ec}} code{{background:#f0f2f5;padding:1px 4px;border-radius:4px;word-break:break-all}}
</style></head><body><main>
<h1>🤖 에이전트 플랫폼 연결</h1>
<p>허용하면 아래 주소의 앱이 <b>내 권한으로</b> 에이전트에게 질문하고 답을 받을 수 있습니다.</p>
<p>보낼 곳: <b>{host}</b><br><code>{redirect}</code><br><span class="muted">앱이 스스로 밝힌 이름: {client}</span></p>
<p class="muted">직접 연결을 시작하지 않았거나 보낼 곳이 낯설면 <b>거부</b>하세요. 에이전트는 내 도구 권한·토큰 한도·데이터 권한으로 실행되며,
데이터를 바꾸는 도구는 이 연결에서 실행되지 않습니다.</p>
{error}
<form method="post" action="/mcp-auth/login">
<input type="hidden" name="request" value="{request}">
{login}
<div class="row"><button class="ok" name="decision" value="allow">허용</button>
<button class="no" name="decision" value="deny" formnovalidate>거부</button></div>
</form></main></body></html>"""


def _page(http: Request, s: Session, request_id: str, row: OAuthGrant, error: str = "", status: int = 200) -> HTMLResponse:
    client = s.get(OAuthClient, row.client_id)
    redirect = (row.params or {}).get("redirect_uri", "")
    if mock_login_allowed(http):
        users = s.scalars(select(User).where(User.is_active.is_(True)).order_by(User.username)).all()
        options = "".join(f'<option value="{html.escape(u.username)}">{html.escape(u.username)} — '
                          f'{html.escape(u.display_name or "")} ({html.escape(u.department or "")})</option>' for u in users)
        login = f'<label>사용자 (개발계 MOCK 로그인 — 운영에서는 SSO)</label><select name="username" required>{options}</select>'
    else:
        login = ('<label>플랫폼 API 키 (관리자 → 사용자 → 외부 연동용 API 키)</label>'
                 '<input type="password" name="api_key" autocomplete="off" required placeholder="ap_...">')
    body = PAGE.format(host=html.escape(urlparse(redirect).hostname or "?"), redirect=html.escape(redirect),
                       client=html.escape((client.client_name if client else None) or row.client_id),
                       error=f'<p class="err">{html.escape(error)}</p>' if error else "", request=html.escape(request_id),
                       login=login)
    # 다른 사이트가 이 화면을 프레임에 넣어 클릭을 유도하지 못하게 한다
    return HTMLResponse(body, status_code=status, headers={"X-Frame-Options": "DENY", "Cache-Control": "no-store",
                                                          "Content-Security-Policy": "frame-ancestors 'none'"})


def _expired() -> HTMLResponse:
    return HTMLResponse("<p>로그인 요청이 만료되었거나 잘못되었습니다. 연결을 처음부터 다시 시작하세요.</p>", status_code=400)


@router.get("/mcp-auth/login", response_class=HTMLResponse)
def login_page(http: Request, request: str):
    with SessionLocal() as s:
        row = _grant(s, "pending", request)
        return _page(http, s, request, row) if row else _expired()


@router.post("/mcp-auth/login")
def login_submit(http: Request, request: str = Form(...), decision: str = Form("deny"),
                 username: str | None = Form(None), api_key: str | None = Form(None)):
    with SessionLocal() as s:
        row = _grant(s, "pending", request)
        if row is None:
            return _expired()
        p = row.params or {}
        if decision != "allow":
            s.delete(row)
            audit.record(s, None, "oauth.authorize", target_type="oauth_client", target_id=row.client_id,
                         outcome="denied", detail={"reason": "user_denied"})
            return RedirectResponse(construct_redirect_uri(p["redirect_uri"], error="access_denied", state=p.get("state")),
                                    status_code=302)
        mock = mock_login_allowed(http) and bool(username)
        if mock:
            user = s.scalar(select(User).where(User.username == username))
        elif api_key:
            user = s.scalar(select(User).where(User.api_key_hash == hash_api_key(api_key.strip())))
        else:
            user = None
        if user is None or not user.is_active:
            audit.record(s, None, "oauth.authorize", target_type="oauth_client", target_id=row.client_id,
                         outcome="denied", detail={"reason": "login_failed"})
            return _page(http, s, request, row, "로그인에 실패했습니다. 입력값을 확인하세요.", status=401)
        if not can_use_mcp(user):
            audit.record(s, user, "oauth.authorize", target_type="oauth_client", target_id=row.client_id,
                         outcome="denied", detail={"reason": "mcp_not_allowed"})
            return _page(http, s, request, row, "MCP 사용이 허용되지 않은 사용자입니다. 플랫폼 관리자에게 요청하세요.", status=403)
        code = secrets.token_urlsafe(32)
        s.add(OAuthGrant(kind="code", token_hash=_h(code), client_id=row.client_id, user_id=user.id, scopes=row.scopes,
                         resource=row.resource, params={**p, "key": _key_mark(user)}, expires_at=time.time() + CODE_TTL))
        s.delete(row)
        audit.record(s, user, "oauth.authorize", target_type="oauth_client", target_id=row.client_id,
                     detail={"login": "mock" if mock else "api_key"})
        return RedirectResponse(construct_redirect_uri(p["redirect_uri"], code=code, state=p.get("state")), status_code=302)
