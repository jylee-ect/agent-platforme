import logging
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from starlette.routing import Route

from .config import (AUTH_MODE, DEFAULT_MODEL, DEFAULT_REASONING_EFFORT, MCP_ENABLED, MCP_PUBLIC_URL,
                     MOCK_DATA_PLATFORM_URL, SCHEDULER_ENABLED)
from .context import client_ip
from .db import SessionLocal, init_db
from . import connectors as connectors_engine
from .routers import (agents, connectors, conversations, files, governance, mcp_connections, orchestrations, playground,
                      routing, runs, schedules, users, webhooks)
from .scheduler import SchedulerThread
from .security import bootstrap

log = logging.getLogger("agent_platform")

# 에이전트를 MCP 서버로도 제공 ({MCP_PUBLIC_URL}/mcp). OAuth 로그인 화면은 FastAPI 라우터, 나머지는 SDK 앱
mcp_server, mcp_app = (None, None)
if MCP_ENABLED:
    from . import mcp_oauth
    from .mcp_server import build_http_app
    if AUTH_MODE == "mock" and not mcp_oauth.public_url_is_local():
        # 공개 주소인데 mock 식별(X-User 로 누구나 행세)이면 커넥터를 열지 않는다
        log.error("MCP 서버를 끕니다: AUTH_MODE=mock 에서는 MCP_PUBLIC_URL 이 로컬 주소여야 합니다 (현재 %s)", MCP_PUBLIC_URL)
    else:
        try:
            mcp_server, mcp_app = build_http_app()
        except ValueError as e:  # 예: 로컬이 아닌 http:// 주소 (OAuth 발급자는 https 여야 함)
            log.error("MCP 서버를 끕니다: MCP_PUBLIC_URL 설정 오류 - %s", e)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    with SessionLocal() as session:
        bootstrap(session)
        connectors_engine.load_all(session)  # 커넥터 도구 등록 (마지막 동기화 결과 사용)
    scheduler = SchedulerThread() if SCHEDULER_ENABLED else None
    if scheduler:
        scheduler.start()
    async with AsyncExitStack() as stack:
        if mcp_server is not None:
            # MCP 앱을 경로별로 붙였으므로 그 앱의 lifespan 은 실행되지 않는다 → MCP 세션 관리자를 여기서 연다
            await stack.enter_async_context(mcp_server.session_manager.run())
        yield
    if scheduler:
        scheduler.stop()


app = FastAPI(
    title="Agent Platform API",
    version="0.10.0",
    lifespan=lifespan,
    description="`/health`, `/auth/personas`, `/auth/login`, `/auth/logout` 을 제외한 모든 API 는 사용자 식별이 필요합니다 "
                "(웹훅 수신 `/hooks/{id}` 는 사용자 대신 `X-Webhook-Token` 으로 인증). "
                "mock 모드에서는 우측 상단 Authorize 의 `X-User` 에 아이디(admin, admin2, security, user_a, user_a2, user_b, user_c, user_d)를 넣으세요. "
                f"MCP 서버: `{MCP_PUBLIC_URL}/mcp` (OAuth 또는 플랫폼 API 키 Bearer).",
)


@app.middleware("http")
async def capture_client_ip(request: Request, call_next):
    # 감사 로그에 접속 IP 를 남기기 위해 요청 컨텍스트에 저장한다
    token = client_ip.set(request.client.host if request.client else None)
    try:
        return await call_next(request)
    finally:
        client_ip.reset(token)


# 포털(React 빌드). web/dist 가 있을 때만 /app 에서 제공한다 (없으면 API 만 뜬다)
WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"
# 포털 화면이 불러올 수 있는 출처를 자기 서버로 제한한다 (LLM 답변 속 외부 이미지·스크립트 차단).
# style 의 unsafe-inline 은 컴포넌트 라이브러리가 스타일을 주입하기 때문. mock 모드에서는 MOCK 데이터 플랫폼(브라우저가 직접 호출) 허용
PORTAL_CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; "
              f"connect-src 'self'{' ' + MOCK_DATA_PLATFORM_URL if AUTH_MODE == 'mock' else ''}; "
              "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


@app.middleware("http")
async def portal_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/app"):
        response.headers.setdefault("Content-Security-Policy", PORTAL_CSP)
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        if not request.url.path.startswith("/app/assets/"):
            response.headers.setdefault("Cache-Control", "no-cache")  # index.html 은 새 빌드를 바로 받게
    return response


@app.get("/health", tags=["system"])
def health():
    return {"status": "ok", "auth_mode": AUTH_MODE, "default_model": DEFAULT_MODEL,
            "default_reasoning_effort": DEFAULT_REASONING_EFFORT, "scheduler": SCHEDULER_ENABLED,
            "mcp": {"enabled": mcp_app is not None, "url": f"{MCP_PUBLIC_URL}/mcp"},
            # (mock 모드 전용) 포털의 'MOCK 데이터 관리' 화면이 브라우저에서 직접 부를 주소
            "mock_data_platform_url": MOCK_DATA_PLATFORM_URL if AUTH_MODE == "mock" else None,
            "portal": WEB_DIST.is_dir()}


for module in (users, agents, conversations, files, orchestrations, runs, routing, schedules, webhooks, connectors, governance,
               mcp_connections, playground):
    app.include_router(module.router)

if WEB_DIST.is_dir():
    app.frontend("/app", directory=WEB_DIST, fallback="index.html")

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse("/app/")

if mcp_app is not None:
    app.include_router(mcp_oauth.router)
    # SDK 앱의 경로(/mcp, /authorize, /token, /register, /revoke, /.well-known/*)만 정확히 연결한다.
    # 루트('/')에 mount 하면 나머지 모든 경로를 SDK 앱이 받아 FastAPI 의 405·JSON 404·슬래시 리다이렉트가 깨지고,
    # 접두어 아래에 mount 하면 /mcp 가 307 로 바뀌고 /.well-known 위치도 어긋난다
    for _route in mcp_app.routes:
        app.router.routes.append(Route(_route.path, endpoint=mcp_app))
