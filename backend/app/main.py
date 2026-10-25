from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

from .config import AUTH_MODE, DEFAULT_MODEL, DEFAULT_REASONING_EFFORT, SCHEDULER_ENABLED
from .context import client_ip
from .db import SessionLocal, init_db
from .routers import agents, conversations, governance, knowledge, routing, schedules, users
from .scheduler import SchedulerThread
from .security import bootstrap


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    with SessionLocal() as session:
        bootstrap(session)
    scheduler = SchedulerThread() if SCHEDULER_ENABLED else None
    if scheduler:
        scheduler.start()
    yield
    if scheduler:
        scheduler.stop()


app = FastAPI(
    title="Agent Platform API",
    version="0.4.0",
    lifespan=lifespan,
    description="`/health`, `/auth/personas` 를 제외한 모든 API 는 사용자 식별이 필요합니다. "
                "mock 모드에서는 우측 상단 Authorize 의 `X-User` 에 아이디(admin, user_a, user_a2, user_b)를 넣으세요.",
)


@app.middleware("http")
async def capture_client_ip(request: Request, call_next):
    # 감사 로그에 접속 IP 를 남기기 위해 요청 컨텍스트에 저장한다
    token = client_ip.set(request.client.host if request.client else None)
    try:
        return await call_next(request)
    finally:
        client_ip.reset(token)


@app.get("/health", tags=["system"])
def health():
    return {"status": "ok", "auth_mode": AUTH_MODE, "default_model": DEFAULT_MODEL,
            "default_reasoning_effort": DEFAULT_REASONING_EFFORT, "scheduler": SCHEDULER_ENABLED}


for module in (users, agents, conversations, routing, schedules, knowledge, governance):
    app.include_router(module.router)
