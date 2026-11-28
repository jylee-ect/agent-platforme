import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# OpenAI(GPT) API 키. 환경변수 GPT_API 에서 읽는다.
GPT_API_KEY = os.getenv("GPT_API", "")
# Azure OpenAI·사내 프록시 등을 쓸 때만 지정
GPT_BASE_URL = os.getenv("GPT_BASE_URL") or None
DEFAULT_MODEL = os.getenv("GPT_MODEL", "gpt-6-luna")
# 에이전트 생성 시 reasoning_effort 를 생략하면 쓰는 값. 빈 문자열이면 API에 보내지 않는다.
# gpt-6 계열은 Chat Completions 에서 도구를 쓰려면 'none' 이어야 하고, gpt-4.x 는 이 인자 자체를 거부한다.
DEFAULT_REASONING_EFFORT = os.getenv("GPT_REASONING_EFFORT", "none") or None

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'agent_platform.db'}")
# PostgreSQL: DATABASE_URL 의 데이터베이스가 없으면 시작 시 만든다 (계정에 CREATEDB 권한 필요).
# 운영에서는 DB 관리자가 DB를 만들고 false 로 둔다. 테이블은 이 설정과 관계없이 시작 시 자동 생성
DB_AUTO_CREATE = os.getenv("DB_AUTO_CREATE", "true").lower() in ("1", "true", "yes")

# 한 번의 사용자 요청에서 LLM ↔ 도구 왕복을 최대 몇 번까지 허용할지
MAX_AGENT_STEPS = int(os.getenv("MAX_AGENT_STEPS", "8"))

# ---------- 거버넌스 ----------

# 사용자 식별 방식
#   mock    : X-User 헤더의 아이디로 식별 (비밀값 없음, 테스트용 페르소나 자동 생성). 운영 금지
#   api_key : X-API-Key 헤더만 허용
# 두 모드 모두 X-API-Key(외부 시스템 연동용 키)는 받는다. 운영에서는 SSO 로 교체한다.
AUTH_MODE = os.getenv("AUTH_MODE", "mock")

# 사용자가 한 명도 없을 때(최초 실행) 이 키로 관리자 계정을 만든다.
# 비어 있으면 키를 새로 생성해 INITIAL_ADMIN_KEY_FILE 에 저장한다.
ADMIN_API_KEY = os.getenv("ADMIN_API_KEY", "")
INITIAL_ADMIN_KEY_FILE = BASE_DIR / "initial_admin_key.txt"

# 사용자 입력의 개인정보(주민등록번호·카드번호·휴대폰번호)를 GPT 전송·저장 전에 마스킹
PII_MASKING = os.getenv("PII_MASKING", "true").lower() in ("1", "true", "yes")

# 사용자 1명의 하루(서버 현지 시각 기준) 토큰 한도의 '초기값'. 0 이면 제한 없음
# 최초 실행 시 DB 설정으로 복사되며, 이후에는 관리자 화면에서 바꾼다 (사용자별 개별 한도도 가능)
DAILY_TOKEN_LIMIT = int(os.getenv("DAILY_TOKEN_LIMIT", "200000"))

# ---------- 자동 라우팅 · 스케줄 ----------

# 요청에 맞는 에이전트를 고르는 데 쓰는 모델 (기본: GPT_MODEL)
ROUTER_MODEL = os.getenv("GPT_ROUTER_MODEL", DEFAULT_MODEL)
ROUTER_REASONING_EFFORT = os.getenv("GPT_ROUTER_REASONING_EFFORT", DEFAULT_REASONING_EFFORT or "") or None
# 후보 에이전트가 이보다 많으면 키워드로 먼저 추린 뒤 모델에게 보여준다
ROUTER_MAX_CANDIDATES = int(os.getenv("ROUTER_MAX_CANDIDATES", "30"))
# 백엔드 안에서 스케줄을 확인하는 주기(초). SCHEDULER_ENABLED=false 면 끈다 (워커가 여러 개면 1곳에서만 켤 것)
SCHEDULER_ENABLED = os.getenv("SCHEDULER_ENABLED", "true").lower() in ("1", "true", "yes")
SCHEDULER_POLL_SECONDS = int(os.getenv("SCHEDULER_POLL_SECONDS", "15"))

# ---------- 멀티 에이전트 · 웹훅 ----------

# 요청을 나눠 여러 에이전트에게 맡기고 결과를 종합하는 오케스트레이터 모델 (기본: 라우터와 같음)
ORCH_MODEL = os.getenv("GPT_ORCH_MODEL", ROUTER_MODEL)
ORCH_REASONING_EFFORT = os.getenv("GPT_ORCH_REASONING_EFFORT", ROUTER_REASONING_EFFORT or "") or None
# 요청 1건에서 오케스트레이터 판단 횟수, 에이전트 위임 횟수 상한 (비용·무한 반복 방지)
ORCH_MAX_ROUNDS = int(os.getenv("ORCH_MAX_ROUNDS", "6"))
ORCH_MAX_DELEGATIONS = int(os.getenv("ORCH_MAX_DELEGATIONS", "8"))
# 한 번에 맡긴 서로 독립된 작업을 동시에 실행할 최대 개수. SQLite 는 동시 쓰기에 약해 항상 1(순차)
ORCH_MAX_PARALLEL = 1 if DATABASE_URL.startswith("sqlite") else max(1, int(os.getenv("ORCH_MAX_PARALLEL", "4")))
# 웹훅으로 받을 수 있는 이벤트 본문 최대 크기(바이트)
WEBHOOK_MAX_BYTES = int(os.getenv("WEBHOOK_MAX_BYTES", "32768"))

# ---------- 커넥터 ----------

# 커넥터가 연결·호출할 수 있는 호스트의 '초기값' (쉼표 구분, '*.example.com' = 하위 도메인 전체).
# 최초 이후에는 관리자 화면(커넥터 → 허용 주소)에서 바꾼 값(설정 connector_allowed_hosts)을 쓴다
CONNECTOR_ALLOWED_HOSTS = os.getenv("CONNECTOR_ALLOWED_HOSTS", "127.0.0.1,localhost")

# ---------- MCP 서버 (에이전트를 외부 MCP 클라이언트에 제공: Claude Desktop·claude.ai 커넥터, Claude Code 등) ----------

MCP_ENABLED = os.getenv("MCP_ENABLED", "true").lower() in ("1", "true", "yes")
# 외부에서 이 서버에 접속하는 주소 (OAuth issuer·리소스 식별자). 운영: https://<도메인> (443, 공인 DNS)
MCP_PUBLIC_URL = os.getenv("MCP_PUBLIC_URL", "http://127.0.0.1:8000").rstrip("/")
# Host 헤더 허용 목록 (DNS rebinding 방지, 쉼표 구분, '호스트:*' = 모든 포트). 비우면 MCP_PUBLIC_URL 호스트 + 로컬
MCP_ALLOWED_HOSTS = os.getenv("MCP_ALLOWED_HOSTS", "")
# Origin 헤더가 있을 때 허용할 출처 (Origin 이 없는 서버 간 요청은 그대로 통과)
MCP_ALLOWED_ORIGINS = os.getenv("MCP_ALLOWED_ORIGINS", "https://claude.ai,https://claude.com")
# 사용자 1명이 1분에 부를 수 있는 MCP 도구 호출 수 (에이전트 실행 폭주·비용 방지)
MCP_RATE_PER_MINUTE = int(os.getenv("MCP_RATE_PER_MINUTE", "20"))
# 동시에 실행하는 MCP 에이전트 호출 수 (전체 / 사용자 1명). 에이전트 실행은 오래 걸려 스레드를 오래 잡는다
MCP_MAX_CONCURRENT = int(os.getenv("MCP_MAX_CONCURRENT", "8"))
MCP_MAX_CONCURRENT_PER_USER = int(os.getenv("MCP_MAX_CONCURRENT_PER_USER", "2"))
OAUTH_ACCESS_TTL = int(os.getenv("OAUTH_ACCESS_TTL", "3600"))  # 초
OAUTH_REFRESH_TTL = int(os.getenv("OAUTH_REFRESH_TTL", str(30 * 24 * 3600)))
# 한 번 로그인으로 refresh 를 이어 쓸 수 있는 최대 기간 (넘으면 다시 로그인)
OAUTH_FAMILY_MAX = int(os.getenv("OAUTH_FAMILY_MAX", str(90 * 24 * 3600)))
# 동적 등록에서 허용할 돌아갈 주소 (정확히 일치, 쉼표 구분). 로컬 주소(http://127.0.0.1·localhost, 포트 무관)는 항상 허용
OAUTH_ALLOWED_REDIRECTS = os.getenv("OAUTH_ALLOWED_REDIRECTS",
                                    "https://claude.ai/api/mcp/auth_callback,https://claude.com/api/mcp/auth_callback")
# 접속 IP 하나가 1시간에 할 수 있는 클라이언트 등록 수 (인증 없이 부를 수 있는 /register 남용 방지)
OAUTH_REGISTER_PER_HOUR = int(os.getenv("OAUTH_REGISTER_PER_HOUR", "60"))

# ---------- 포털 (웹 화면: React 빌드를 /app 에서 제공) ----------

# 웹 화면 로그인 세션(쿠키) 유지 시간. 쿠키에는 무작위 토큰만 두고 DB(web_sessions)에는 그 해시만 저장한다
SESSION_TTL_HOURS = float(os.getenv("SESSION_TTL_HOURS", "12"))
# HTTPS 로 제공할 때 true (쿠키 Secure 속성). 평문 HTTP 개발 환경에서는 false 여야 쿠키가 저장된다
SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "false").lower() in ("1", "true", "yes")
# 쿠키로 인증된 변경 요청을 받아 줄 출처 (쉼표 구분). 요청의 Host 와 같은 출처는 항상 허용. 개발 서버(Vite) 주소가 기본값
PORTAL_ORIGINS = os.getenv("PORTAL_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
# 플레이그라운드 대화형 모드에서 'AI 클라이언트' 역할을 하는 모델과 추론 강도 (추론 요약을 받으려면 none 이 아니어야 함)
PLAYGROUND_MODEL = os.getenv("PLAYGROUND_MODEL", DEFAULT_MODEL)
PLAYGROUND_REASONING_EFFORT = os.getenv("PLAYGROUND_REASONING_EFFORT", "medium")
# (mock 모드 전용) 포털의 'MOCK 데이터 관리' 화면이 브라우저에서 직접 부를 MOCK 데이터 플랫폼 주소.
# 플랫폼 백엔드는 이 주소로 중계하지 않는다 (데이터 접근에 관여하지 않는 원칙 유지)
MOCK_DATA_PLATFORM_URL = os.getenv("DATA_PLATFORM_URL", "http://127.0.0.1:9203").rstrip("/")

# ---------- 문서 (데이터 플랫폼) ----------

# 문서는 플랫폼에 저장하지 않고 데이터 플랫폼에서 가져온다. 에이전트 문서 범위(컬렉션) 목록을 읽을 커넥터 이름
DOCS_CONNECTOR = os.getenv("DOCS_CONNECTOR", "dp_docs")
