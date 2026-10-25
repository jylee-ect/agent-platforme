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

# ---------- 지식 소스 ----------

# 데이터 플랫폼 구축 전까지 쓰는 로컬 표준 문서 폴더 (llms.txt + 문서 파일)
KNOWLEDGE_DIR = Path(os.getenv("KNOWLEDGE_DIR", str(BASE_DIR / "knowledge" / "standards")))
