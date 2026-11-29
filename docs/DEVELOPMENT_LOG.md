# 개발 기록 (바이브코딩용)

> **새 AI 코딩 세션을 시작할 때**: 이 파일, [README.md](../README.md), [SDS.md](SDS.md), [GOVERNANCE.md](GOVERNANCE.md)를 먼저 읽힌 뒤 작업을 지시하세요. 사양의 기준은 [reference_usescenario.md](reference_usescenario.md)이고, 구현과의 차이는 [SCENARIO_GAP.md](SCENARIO_GAP.md)에 있습니다. 작업이 끝나면 이 파일의 §1 타임라인과 §7 백로그를 갱신하게 하세요.

---

## 0. 현재 상태 요약 (2026-11-29 기준, v0.10.0)

- **동작 기능**: 에이전트 제작·공유·사용, **멀티 에이전트**(기본 실행 방식: 오케스트레이터가 여러 에이전트에게 나눠 맡기고 종합), **웹훅**(외부 이벤트 → 실행), **스케줄**(매일·주기·한 번, 멀티 에이전트 가능), 단일 에이전트 라우팅 API(`/route`), **커넥터**(MCP 서버·REST API 등록 → 도구 자동 등록), **문서는 데이터 플랫폼에서만**(포털 업로드 → 조각 검색, 에이전트별 문서 범위), 에이전트 목록 API, **관리자 대시보드**, **실행 추적 + 답변 피드백(👍/👎)**, **실행 전 사람 승인**(데이터를 바꾸는 도구), **응답 스트리밍**(채팅·멀티 에이전트), **독립 작업 동시 위임**(PostgreSQL).
- **권한 책임 분리**: 데이터 접근 권한은 **데이터 플랫폼이 판단**. 플랫폼은 기능(도구) 통제 + 요청자 신원을 서명 토큰(`X-Platform-Identity`)으로 전달.
- **데이터 원칙 (사용자 지시, 2026-11-01)**: 에이전트가 쓰는 데이터와 문서는 **모두 데이터 플랫폼에서** 가져온다. 플랫폼은 업무 데이터·문서를 저장하지 않는다. 실제 데이터 플랫폼 전까지 `mock_systems/`가 그 역할.
- **MOCK 사내 시스템**: `mock_systems/` (ITSM MCP :9201, 출입관리 REST :9202, **데이터 플랫폼 :9203 — 인사·영업·문서·고객 4개 서비스 + 범용 테이블(CSV 로 아무 데이터나 넣고 읽기 전용 SQL 로 조회), 서비스마다 다른 권한 방식**). `setup_demo.py` 가 커넥터 7개(`access`, `itsm`, `dp_hr`, `dp_sales`, `dp_docs`, `dp_customers`, `dp_tables`)와 데모 에이전트 7개를 등록. 예시 데이터와 권한 표는 [DATA_PLATFORM_MOCK.md](DATA_PLATFORM_MOCK.md). 백엔드는 `$env:MOCK_ACCESS_TOKEN = "mock-access-token"`, `$env:MOCK_DP_IDENTITY_SECRET = "mock-identity-secret"` 을 넣고 실행해야 함.
- **거버넌스**: 테스트 사용자 6명 전환(mock 식별, `admin2` = 커넥터 승인 담당, `user_c` = 데이터 권한 정지, `security` = 보안 담당자), 역할 4종(**보안 담당자**: 전부 조회·사용, 변경·승인 불가 — 2026-11-29), 공개 범위 + **개인 공유**, 도구별 사용 권한(역할·부서·중지) + **개인별 허용·차단**, 토큰 한도(전체·개별), 감사 로그, 개인정보 마스킹, SSRF 차단, **커넥터 등록 2인 승인·허용 주소 목록·도구 설명 검토**, **쓰기 도구 실행 전 승인**(사람이 없는 실행에서는 제외, 웹훅은 생성 시 선택).
- **스택**: FastAPI + SQLAlchemy(SQLite 기본, PostgreSQL 18 검증 — `DATABASE_URL`) 백엔드, React 포털(`web/`, 백엔드가 `/app/` 에서 제공), OpenAI Chat Completions API(function calling). Streamlit 화면은 2026-11-29 에 제거.
- **표준 모델**: `gpt-6-luna` + `reasoning_effort=none` (도구를 쓰려면 필수). 라우터도 같은 모델.
- **테스트**: 단위 67 + API 78 + 커넥터 46 + 데이터 플랫폼 64 + 웹훅 25 + 멀티 에이전트 19 + 실행 엔진 47 + MCP 61 + 포털 API 29 + 포털 화면(브라우저) 30 + Streamlit 화면 37 = 503개 항목 (PostgreSQL 백엔드, 실제 GPT). 2026-11-25 에 전체 통과, 2026-11-26 에 포털 화면 30개만 다시 돌려 통과(예시 질문 2개 추가). **2026-11-28**: 새 단위 테스트 `unit_dp_tables.py` 79개(범용 테이블·인사 데이터, 서버 불필요)와 `unit_governance.py` 통과. 인사 분석 에이전트는 별도 포트 인스턴스에서 실제 GPT 로 확인(플레이그라운드 12회). **E2E 전체(`web_e2e.py`, `e2e_data_platform.py` 등)는 범용 테이블 추가 뒤 다시 돌리지 않음** — `web_e2e.py` 는 고친 구간만 확인. **2026-11-29**: Streamlit 화면과 그 테스트 37개(`ui_smoke.py`)를 없애 위 합계에서 37개가 빠짐(466개). 같은 날 포털 운영 화면 테스트 `web_e2e_screens.py` 48개 추가, `web_e2e.py` 33개와 함께 임시 인스턴스(:8010, SQLite, 실제 GPT)에서 통과.
- **한 번에 띄우기 (2026-11-26)**: `run_all.cmd`(모든 서비스), `restart.cmd`(끄고 다시). 플레이그라운드 대화형에 MOCK 데이터 기준 예시 질문 21개(`web/src/pages/playgroundExamples.ts`, 사용자별 예상 결과 포함, 실제로 돌려 확인. 2026-11-28 에 '인사 데이터 분석' 5개 추가).
- **포털 (React, v0.10)**: `web/` — 로그인(mock: 역할별 테스트 사용자 선택, 세션 쿠키), 에이전트 관리 + **MCP 공개 요청·승인**, **플레이그라운드**(실제 MCP 경로 호출, 대화형은 모델이 도구를 고르는 단계를 보여 줌), MCP 연결 관리, 사용자별 MCP 사용 허용, MOCK 데이터 관리. 빌드본을 백엔드가 `/app/` 에서 내준다(운영에 Node 서버 없음). **화면은 포털 하나** (Streamlit 은 2026-11-29 에 제거). 같은 날 **에이전트 채팅·멀티 에이전트·스케줄·웹훅·커넥터·대시보드·관리자 화면을 포털에 추가**(`web_e2e_screens.py` 48개 통과). 아직 화면이 없는 것은 MOCK 데이터 플랫폼 시험 콘솔(IAM 편집)뿐.
- **방향 (사용자 지시, 2026-11-25)**: 인증은 접속한 사람 기준, 에이전트는 MCP 서버로 제공(Claude 등에서 커넥터로 연결해 사용). 웹 화면은 등록·관리·시험용. 지금은 SSO 대신 mock 사용자 선택 로그인. 설계: [AUTH_AND_PERMISSIONS.html](AUTH_AND_PERMISSIONS.html), [FRONTEND_ARCHITECTURE.html](FRONTEND_ARCHITECTURE.html)
- **사양 기준 (사용자 지시, 2026-11-26)**: 기능 사양은 [reference_usescenario.md](reference_usescenario.md)의 시나리오에서 나온다. 현재 구현은 46개 중 3개만 대체로 맞음 → [SCENARIO_GAP.md](SCENARIO_GAP.md). 결정: 감사 로그에 SQL·인자를 남긴다(구현 전), 자동 라우팅은 플레이그라운드에 남긴다.
- **문서 구조 (2026-11-28)**: README 는 핵심·실행 방법·문서 안내만. 상세는 `docs/` — [USER_GUIDE.md](USER_GUIDE.md)(화면·기능), [DATA_PLATFORM_MOCK.md](DATA_PLATFORM_MOCK.md)(예시 데이터·권한), [RUNNING.md](RUNNING.md)(실행·환경변수·테스트), [MCP_SERVER.md](MCP_SERVER.md)(Claude 연결).
- **가장 큰 공백**: mock 식별(누구나 관리자 행세 가능), HTTP 평문, 0.0.0.0 노출, 법무 검토 미완. → [GOVERNANCE.md §7](GOVERNANCE.md) P0.

---

## 1. 개발 타임라인

### Session 1 — 2026-10-24 (Claude Code, Opus 5.5)

| # | 사용자 요청 | 수행 내용 | 결과 |
|---|---|---|---|
| 1 | "에이전트 플랫폼 만드는 방법은?" | 개념 안내: 단일 에이전트 앱(A)과 플랫폼/빌더(B) 구분, 구성 요소, 로드맵 | 방향 논의 |
| 2 | "B 방향. GPT API 사용(환경변수 `GPT_API`). 백엔드로 개발하고 프론트는 Streamlit" | ① 환경 확인(Python 3.12.10, `GPT_API` 설정됨) ② 백엔드·프론트 작성 ③ `.venv` 생성 및 의존성 설치 ④ OpenAI SDK가 3.37.0으로 설치되어 `chat.completions` 존재 여부와 사용 가능한 모델 확인 ⑤ 기본 모델 `gpt-4.1-mini` → `gpt-5.4-mini`로 변경 ⑥ API E2E 테스트, Streamlit AppTest | MVP 완성, 테스트 통과 |
| 3 | "0.0.0.0으로 실행. README에 커맨드 정리. docs에 개발 기록, SRS·SDS 작성" | ① 실행 스크립트에 `--host 0.0.0.0`, `--server.address 0.0.0.0` 적용(인자로 변경 가능) ② 프론트 기본 `BACKEND_URL`을 `127.0.0.1`로 변경 ③ 임시 테스트를 `tests/`로 정식화 ④ README 실행 커맨드 정리 ⑤ docs 3종 작성 | 0.0.0.0 대기 확인, 테스트 재통과 |
| 4 | "서비스들 띄울 수 있니" | `run_backend.ps1`, `run_frontend.ps1`을 백그라운드로 실행. 방화벽 확인: `Python312\python.exe`에 인바운드 허용 규칙(Public 프로필)이 있어 이 PC 방화벽은 포트를 막지 않음 | 실행 중 |
| 5 | "gpt-6-luna를 모델로 사용" | ① 모델 존재 확인(gpt-6 계열 4종 사용 가능) ② 그대로 쓰면 도구 호출이 400 오류로 실패하는 것 확인 → 값별 실측(§6 참고) ③ 기본 모델 `gpt-6-luna`로 변경, 에이전트별 `reasoning_effort` 필드 추가(기본 `none`) ④ `init_db`에 nullable 컬럼 자동 추가 로직 추가 ⑤ 화면에 선택란 추가 ⑥ 테스트 2개 항목 추가 | 테스트 16개 통과 |
| 6 | "① 에이전트 리스트 API ② 데이터 플랫폼 전 MOCK으로 회사 표준 문서를 llms.txt 느낌으로 ③ 거버넌스(권한·보안) 계획과 구현" | ① **목록 API**: 기존 `GET /agents`에 권한 필터와 `q`·`tool`·`mine` 추가 ② **표준 문서**: `backend/knowledge/standards/llms.txt` + MOCK 7종(등급 public 1, internal 5, confidential 1), `knowledge.py`(교체 가능한 소스), 도구 3종, `/knowledge/*` API, 화면 ③ **거버넌스**: users·audit_logs 테이블, `security.py`(API 키·해시·부트스트랩), `policy.py`(모든 권한 판단), `guardrails.py`(마스킹), `audit.py`, `context.py`(요청자 컨텍스트), SSRF 차단, 토큰 한도, 관리자 화면·CLI ④ `main.py`를 `routers/` 5개로 분리 ⑤ 기존 에이전트 1개는 관리자 소유·public으로 자동 이관 ⑥ 테스트 3종으로 재작성 ⑦ `docs/GOVERNANCE.md` 신규, SRS·SDS v0.2 | 테스트 86개 통과 |
| 7 | "거버넌스 테스트용으로 관리자·사용자·같은 부서·다른 부서 사용자로 로그인. 인증은 불필요(모두 공용 GPT 키 사용). 도구 권한을 관리자만·사용자만·부서A만 식으로 MOCK, 감사 로그는 관리자, 토큰 한도는 관리자 화면에서 설정. 전사 배포 시 거버넌스 고려사항은?" | ① `AUTH_MODE=mock`: `X-User` 헤더로 식별, `/auth/personas`, 화면은 사용자 선택창 ② 테스트 사용자 4명·데모 에이전트 3개 자동 생성 ③ 도구 권한을 "위험 등급별 부착 제한"에서 **도구별 허용 역할·부서·사용 중지(DB `tool_policies`)** 로 전환, 요청자 기준으로 매 요청 판단, 권한 없는 도구는 모델에 미제공 ④ MOCK 도구 3종(부서A 알람, 부서B 영업, 관리자 현황) ⑤ 토큰 한도를 DB `settings` + `users.daily_token_limit`로 전환 ⑥ 관리자 화면에 도구 권한·토큰 한도 탭 ⑦ 테스트 재작성 ⑧ GOVERNANCE v0.2에 전사 배포 고려사항(§7) | 테스트 104개 통과 |
| 8 | 화면 오류 `module 'api' has no attribute 'personas'` 신고 + "개발계 mock 화면이니 권한 선택해서 들어갈 수 있게" | ① 원인: 20:49부터 떠 있던 Streamlit이 옛 `api` 모듈을 캐시 → 재시작 ② `importlib.reload(api)`로 재발 방지 ③ 로그인을 **"개발계 MOCK 로그인 — 권한 선택" 라디오**로 변경, 백엔드에서 목록을 못 읽으면 기본 4명(`DEV_PERSONAS`)으로 대체 ④ UI 테스트 위젯 순서 수정 | 화면 15개 통과 |

### Session 2 — 2026-10-25 (Claude Code, Opus 5.5)

| # | 사용자 요청 | 수행 내용 | 결과 |
|---|---|---|---|
| 1 | "요청에 맞는 에이전트로 라우팅하는 능력(질의·스케줄 시 알맞은 에이전트 구동)과 화면. 권한·토큰 한도 개인별 적용. 관리자 대시보드" | ① `orchestrator.py`: 요청자 권한 기준 후보(볼 수 있는 에이전트 + 쓸 수 있는/제외 도구) → 라우터 모델이 `select_agent` 강제 함수 호출로 1개 선택 → `run_agent` ② `scheduler.py` + `schedules`·`schedule_runs` 테이블, 백엔드 스레드 실행기(조건부 UPDATE 선점) ③ `user_tool_overrides`(개인 허용·차단, 우선순위 중지>차단>허용>역할·부서), `agents.shared_users`(개인 공유) ④ `/route`, `/schedules`, `/users/{id}/permissions`, `/users/{id}/tool-overrides/{tool}`, `/dashboard`, `/directory` ⑤ 프론트 `ui_common.py` + `views/`(자동 라우팅·스케줄·대시보드·개인별 권한), 첫 화면 = 자동 라우팅 ⑥ 데모 에이전트 "[데모] 사내 규정 안내" 추가(이름 단위 생성 기록) ⑦ 라우팅 토큰을 한도·사용량에 포함 | 테스트 149개 통과. 실측: 부서B 사용자의 알람 요청은 "권한 없음"으로 미실행 |

### Session 3 — 2026-10-31 (Claude Code, Opus 5.5)

| # | 사용자 요청 | 수행 내용 | 결과 |
|---|---|---|---|
| 1 | "서비스 띄워줘" | 이전 세션 종료로 내려간 백엔드·프론트 재실행 (지난 'exit code 4'는 세션 종료에 따른 것) | 실행 |
| 2 | "채팅 → 채팅(에이전트 선택) 혹은 에이전트 채팅으로. 더 챙길 기능 의견" | 메뉴명 **에이전트 채팅**. 의견: 1순위 MCP 도구 연동·에이전트별 지식·이벤트 트리거·쓰기 작업 승인, 2순위 트레이스·평가·버전 관리·스트리밍·워크플로·채널, 3순위 모델 게이트웨이·작업 큐·DB·프론트 전환 | 화면 25개 통과 |
| 3 | "커넥터 구축할 수 있는 방안을 구현할 수 있나?" | ① `mcp` 2.3.0 설치 (2.x: 서버 `MCPServer`, 클라이언트 `Client(streamable_http_client(url, http_client=create_mcp_http_client(headers)))`) ② `connectors.py`: MCP·OpenAPI 기능 발견 → `REGISTRY`에 `<이름>__<기능>` 동적 등록, 호출 대행, 비밀값은 환경변수 참조, 요청자 헤더 전달, 호출 감사 ③ `connectors` 테이블, `/connectors` API(관리자), 화면 🔌 커넥터 ④ OpenAPI는 GET만 기본, 쓰기는 `allow_write` + risk high + 관리자만 ⑤ MOCK 시스템 2종(`mock_systems/`) ⑥ 레지스트리 순회를 복사본 기준으로 (동적 추가·삭제 대비), 사라진 도구는 사유와 함께 제외 ⑦ 개발 DB에 데모 커넥터 `access`·`itsm` 등록 | 테스트 183개 통과 (커넥터 26개 신규) |
| 4 | "todolist 다시 정리해줘" | §7 백로그를 A 바로 착수 / B 결정 대기 / C 전사 확대 전 / D 운영 기반 / 완료로 재편, ID 부여. #2 의견 항목(문서 업로드, 트레이스·피드백, 웹훅, 버전 관리, 채널, 게이트웨이, 작업 큐 등)을 백로그에 반영 | 문서만 변경 |
| 5 | "데이터 접근 권한은 data platform 에서 확인 → mock_systems 에서 다양한 접근 권한 시나리오 테스트. A5 웹훅. 자동 라우팅은 에이전트 1개라 부적합 → multi-agent 구조로" | ① **권한 책임 분리**: `identity.py`(JWT HS256 서명, 120초), 커넥터 `identity_secret_env` → `X-Platform-Identity` 전송, 하위 시스템 401·403은 감사 `denied`(http_status) + 모델에 '우회 금지' 안내 ② **MOCK 데이터 플랫폼** `data_platform.py`(:9203): 인사(항목 단위)·영업(행 단위+집계 공개)·문서(등급+부서 한정)·고객(목적·기간 승인+마스킹+건수 제한), 공통 신원 검증(서명 없음·위조·만료 401, 미등록·정지 403), 권한 원천 `data_platform_iam.json`(재시작 없이 반영), 결정 로그 `/audit/decisions`. 페르소나 `user_c`(정지) 추가 ③ **멀티 에이전트** `multi_agent.py`: 오케스트레이터가 `call_agent(agent_id enum, task)`로 위임 → `run_agent` 재사용, 깊이 1·판단 6회·위임 8회, `orchestrations`·`orchestration_steps`, `/orchestrate`·`/orchestrations`, 화면 첫 메뉴 🤝 멀티 에이전트(협업 과정 표시), 스케줄 미지정 = 멀티 에이전트(`execute`) ④ **웹훅** `webhooks.py`·`/hooks/{id}`·`/webhooks`: 토큰 해시, 202/`wait`, 413·429·403·401, `<event_data>` 구분, 시험 실행, 🪝 화면, `send_event.py` ⑤ `setup_demo.py`(커넥터 6 + 데모 에이전트 5) ⑥ **버그 수정**: 커넥터 삭제 시 도구 권한 행이 남아 같은 이름 재등록 때 옛 권한 상속 → 삭제 시 `purge_policies` + 시작 시 정리 | 테스트 274개 통과 (신규 77개) |
| 6 | "A1 문서는 데이터 플랫폼에 저장. 에이전트는 데이터(문서)를 무조건 데이터 플랫폼에서. 올리기는 데이터 플랫폼 쪽, 권한은 기본안" | ① 처음에 A1을 '플랫폼에 업로드'로 제안했다가 바로잡음 → 원칙을 개발 기록·메모리에 기록 ② **MOCK 데이터 플랫폼 문서 저장소** `dp_docstore.py`: 컬렉션 4개(`data_platform_seed/`), 본문 추출(txt·md·pdf·docx), 약 600자 조각 + 제목, 키워드 조각 검색(조사 줄여 일치) ③ `/documents` API: `collections`, `search`(passages·hidden_count), `read`, `my-access` ④ **문서 포털** `/portal`(HTML) + `/portal/api/*`(데이터 플랫폼 자체 MOCK 로그인 `X-DP-User`), 올리기 규칙 DOC-U1~U3, 삭제 권한, IAM `docs_admin` ⑤ 플랫폼: 내장 문서(`knowledge.py`·`/knowledge`·`*_company_standard(s)`·`backend/knowledge`)·열람 등급 판단 **삭제**, 표준 문서 7종은 seed 로 이동(DOC-001→WRT-001), `agents.doc_collections` + 실행 시 `collections` 인자 고정, `/doc-collections`, 화면 📚 문서·에이전트 '문서 검색 범위'·열람 등급 표시 제거, 없어진 내장 도구의 권한 행 정리 ⑥ `setup_demo.py`: 커넥터 재동기화 + 옛 문서 도구를 쓰던 에이전트 이전 ⑦ **버그 수정**: SQLite 가 삭제된 사용자 id 를 재사용 → 새 사용자가 옛 사용자의 오늘 토큰 사용량을 물려받음 → 계정 생성 이후 기록만 합산 | 테스트 294개 통과 |
| 7 | "사용 로그·에이전트 등을 DB로 관리하게 PostgreSQL 쓰고 싶다. 환경변수는? / Prisma 로? → 1번(DB 자동 생성)만" | ① PostgreSQL 18.6(`D:\PostgreSQL\18`, 5432) 확인, `psycopg[binary]` 설치·`requirements.txt` 추가 ② `DATABASE_URL` 형식 안내, DB `agentplatform` 생성, 테이블 15개 자동 생성·`setup_demo` 확인 ③ Prisma 대신 기존 SQLAlchemy 유지 (Prisma 는 Node.js용, Python 판은 유지보수 중단, 전면 재작성 필요). Alembic 은 '배보다 배꼽'이라 보류 ④ `DB_AUTO_CREATE`(기본 true): 시작 시 PostgreSQL DB가 없으면 `postgres` 관리 DB에 붙어 생성 (`db.ensure_database`) | PostgreSQL 에서 전체 테스트 FAIL 없음, 자동 생성 임시 DB로 확인 |
| 8 | "A11 데이터는 데이터 플랫폼이니 제외 / A2 있으면 좋음 / A3 불필요 / A4 가능한가?(human-in-the-loop) / A6·A8 필요 / A9 웹훅 만들 때 쓰기 차단 여부만 / A7 스트리밍 true·false" + 결정(A4 구현, 커넥터는 제작자 요청 → 관리자 승인, 스트리밍은 채팅·멀티 에이전트 모두, 한 번에 진행) | ① **A11**: 플랫폼 내장 업무 데이터 도구(`get_security_alarm_summary`·`get_sales_pipeline`) 삭제, 시작 시 에이전트에서 없어진 내장 도구 정리, `[데모] 부서B 영업 도우미` 삭제(setup_demo), 부서 권한 시험은 시각 도구를 시험 중에만 부서A 전용으로 바꿔 수행 ② **런타임 재구성** `runtime.agent_events`(이벤트 생성기) — `run_agent`는 이를 소비 ③ **A2 실행 추적** `run_traces`(모델 호출·도구·승인·위임 단계별 시간·토큰), `/runs`, 본인=전체·관리자=메타데이터, **피드백** `/runs/{id}/feedback`(👍/👎+의견), `/feedback`(관리자), 대시보드 '답변 품질' ④ **A4 실행 전 승인** `tool_approvals`, 도구 권한 `requires_approval`(기본: 데이터를 바꾸는 도구), 채팅은 승인 대기 → `/conversations/{id}/approvals/{aid}` 승인·거부 후 이어서 실행, 사람이 없는 실행(스케줄·위임)은 제외 ⑤ **A7 스트리밍** `stream=true` → SSE(`streaming.py`), 화면 토글(기본 켬) ⑥ **A8 동시 위임** 한 번에 맡긴 작업을 스레드·위임별 DB 세션으로 동시에(`ORCH_MAX_PARALLEL`, SQLite 는 순차) ⑦ **A9** 웹훅 `block_write_tools`(기본 차단) ⑧ **A6** 커넥터 등록 요청(제작자·관리자) → 요청자가 아닌 관리자 승인, 연결 정보 변경 시 재승인, 허용 주소 목록(`/connectors/allowed-hosts`, 호출 시점에도 확인), 도구 설명 지문(해시)이 바뀌거나 새 도구면 검토 전 미등록. 페르소나 `admin2`, MOCK 출입관리 `/mock/tamper-description`(도구 오염 시험) | 테스트 359개 통과 (신규 e2e_runtime 38개, PostgreSQL) |
| 9 | "데이터플랫폼 (mock)도 streamlit에 보이게 하자 여러가지 테스트할 수 있게" | ① MOCK 데이터 플랫폼 **시험 콘솔 API** `/console/*`(MOCK 전용): 조회 API 목록, 고른 사용자 신원으로 실제 호출(서명은 데이터 플랫폼이 직접 → 화면은 비밀값 모름, 발급자 `dp-console`), 권한(IAM) 편집·초기화(`data_platform_store/iam.json` 우선, 기본 시나리오 파일은 그대로), 원본 데이터, 판단 기록 비우기. 판단 기록에 발급자(`issuer`) 추가 ② 화면 **🧪 데이터 플랫폼 (MOCK)** (mock 모드에서 전체): 조회 시험·사용자 비교·문서(올리기·삭제)·권한(IAM) 편집·판단 기록·원본 데이터 탭 ③ `e2e_data_platform`은 시작 시 IAM 초기화 | 테스트 370개 통과 |
| 10 | "사용자 답변 기반으로 docx·xlsx 파일 만들 수 있나? '워드 파일 만들어줘' 하면 다운로드 버튼" | ① 파일 도구 `create_word_document`·`create_excel_file`(`tools/file_tools.py`): 모델이 구조화된 내용(제목·절·글머리표·표 / 시트·열·행)을 넘기면 `generated_files`에 **내용만 저장**, 내려받을 때 `files.py`가 생성(python-docx·**openpyxl 추가**) ② **자동 도구**(`runtime.AUTO_TOOLS`): 에이전트에 붙이지 않아도 쓸 수 있고 권한이 없으면 조용히 빠짐, 위임받은 에이전트는 제외 → 멀티 에이전트는 오케스트레이터가 결과를 모아 직접 만듦 ③ 응답 `files`, `GET /files`·`/files/{id}`(본인만), 대화·작업 삭제 시 함께 삭제, 감사 `file.create`·`file.download` ④ 화면: 답변 아래 📄/📊 내려받기 버튼(채팅 기록·멀티 에이전트 요청별) | 단위 통과, 통합 확인(다운로드·권한·삭제·화면 버튼). **GPT API 키 만료로 AI 호출 E2E 미실행** |
| 11 | "에이전트를 MCP 방식으로 서빙할 수 있나? (나중에 별도 서버에 띄워 Claude Desktop 에 커넥터로 연결)" | ① 조사(병렬 + 검증): Claude 커스텀 커넥터는 Anthropic 클라우드에서 접속 → 공인 HTTPS 443·IPv4·방화벽 160.79.104.0/21, 사용자별 권한에는 OAuth(DCR·PKCE·RFC 9728) 필요(고정 헤더는 베타·조직 공용 키), 도구 제한 240초 ② **MCP 서버** `mcp_server.py`(도구 3개, 연결한 사용자 권한, approval=block, 호출 수·동시 실행 제한, 감사) + 백엔드 `/mcp` 에 경로별 연결 + stdio(`backend/mcp_stdio.py`) ③ **OAuth 인가 서버** `mcp_oauth.py`(SDK provider 구현, 로그인·동의 화면, 토큰 해시 저장) + 플랫폼 API 키 Bearer ④ **MOCK LLM** `mock_systems/mock_llm.py`(OpenAI 호환, 키 없이 시험) ⑤ **보안 리뷰 2회**(4관점 + 반박 검증 29건 → 실제 12가지, 수정 후 재검증 8가지): 돌아갈 주소 허용 목록(동의 피싱 재현됨), 키 재발급·비활성화·삭제 시 토큰 폐기 + 키 지문 바인딩(경합 25회 중 2회 → 0회), 코드·refresh 원자적 교환·재사용 폐기·10초 유예, mock 로그인 루프백 제한·공개 주소면 MCP 미기동, 이벤트 루프 차단 제거, 루트 mount 제거, 파일 도구 승인 규칙(단일·멀티), 빈 대화·고아 파일 정리 | e2e_mcp 42개 통과 (MOCK LLM), 단위 통과 |
| 12 | "LLM 은 GPT_API 사용해" / "환경변수에 키 바꿨어 다시 업뎃해줘" | ① 백엔드를 MOCK LLM 대신 GPT_API(사용자 환경변수의 새 키)로 재시작, 지시를 메모리에 기록 ② 실제 GPT 로 전체 9종 실행 → 1건 실패: 웹훅 기본 요청문('상황 요약과 필요한 조치를 정리')을 보고 AI 가 **요청하지 않은 Word·Excel 파일**을 만듦 ③ 웹훅 실행(단일·멀티)에서는 파일 도구 제외, 파일 도구 설명을 '명시적으로 파일을 원할 때만'으로 강화 | 전체 425개 통과 (실제 GPT) |
| 13 | "frontend 가 streamlit 이라 ui 제약… node.js 기반으로 가능한가?" → "아키텍처부터" → "서비스 분리" → "사용자별 인증체계·권한 나열, 에이전트는 다 mcp 서버 기반" → "로그인 구현, mock 사용자 선택 / 에이전트별 mcp 공개 / 포털 playground / 연결 관리 / 제작자 요청 → 관리자 승인" → "1~3 추천대로, 데이터 추가·수정·삭제 mock 화면, AI 추론·진행 단계도 보고 싶다" | ① 설계 문서 2개(프런트엔드 전환 초안 2판, 인증·권한·기능 구상). 조사 결과 Next.js 대신 **React 정적 빌드 + FastAPI 서빙**으로 결정 ② 백엔드: 웹 로그인 세션(쿠키)·같은 출처 검사, 에이전트 **MCP 공개 승인**(구성 변경 시 재승인), 사용자별 **MCP 사용 허용**, MCP 연결 관리, **플레이그라운드**(실제 MCP 경로 + 대화형: Responses API 로 모델이 MCP 도구를 고름), `/app` 서빙·CSP ③ **포털**(`web/`, React 19 + Vite 8 + Ant Design 6) 화면 7개 ④ MOCK 데이터 플랫폼: 데이터 추가·수정·삭제 API + CORS ⑤ MCP `list_agents` 검색을 단어 단위로(대화형 시험에서 긴 검색어로 0건이 나오는 것 발견) ⑥ Streamlit 인증 헤더를 스레드별로(동시 사용자 신원 혼선 방지) ⑦ 백엔드·Streamlit 을 127.0.0.1 로만 다시 띄움(로그에서 외부 스캐너 접속 확인, 성공한 요청은 없음) | 전체 501개 통과 (실제 GPT) |

### Session 4 — 2026-11-26 ~ 2026-11-29 (Claude Code, Fable 5.2)

| # | 사용자 요청 | 수행 내용 | 결과 |
|---|---|---|---|
| 1 | (2026-11-26, 앞 대화) 한 번에 띄우기, 플레이그라운드 예시 질문 | `run_all.py`·`run_all.cmd`(모든 서비스), `restart.cmd`(끄고 다시). 플레이그라운드 대화형에 예시 질문 16개(`playgroundExamples.ts`, 사용자별 예상 결과) | 포털 화면 30개 통과 |
| 2 | "구현된 내용이랑 reference_usescenario.md 를 비교해 뭐가 다른지. 코드 수정하지 말고 피드백" | 시나리오 46개를 코드·문서와 대조. 3개 대체로 구현, 18개 부분, 23개 없음. 방향이 다른 점 11가지(에이전트 승인·카드 없음, 자동 실행이 개인 권한, 웹훅은 범위 밖, 결과 미적재, 보안 G/W 미흡, 보안 담당 역할 없음, 연계 미승인, 권한 층이 하나 더, 감사 로그에 본문·인자 없음 등) | 코드 수정 없음. [SCENARIO_GAP.md](SCENARIO_GAP.md) |
| 3 | "자동 라우팅이 뭐야 / 두 겹으로 줄인다는 것 설명 / 감사 로그는 남겨야 할 듯" | 설명(SCENARIO_GAP §6). **결정: 감사 로그에 SQL·인자를 남긴다** | 구현 전 (백로그 A21) |
| 4 | "자동 라우팅은 플레이그라운드라도 남기자. mock 데이터 플랫폼을 만들어 줘: 같은 웹 서비스에서 UI 로 접근, mock data 를 자유롭게 넣고 CSV(전체 또는 추가) 업로드" + 결정(범용 테이블을 기존 4개 서비스 옆에 추가 / React 포털 메뉴 / 테이블+컬럼+행 권한) | ① **범용 테이블** `mock_systems/dp_tables.py`: SQLite 저장(행은 JSON), CSV 올리기(새 테이블·행 추가·전체 교체, UTF-8·CP949, 형식 추론, 10MB·5만 행), 테이블 권한(조회 허용 대상·행 필터 부서/본인·컬럼 마스킹/숨김·전체 열람 예외), **읽기 전용 SQL**(요청자에게 허용된 행·컬럼만 담은 임시 메모리 DB 에서 SELECT 1문장, authorizer·3초 제한) ② API: 에이전트용 `/tables/*` 4개(`list_tables`·`describe_table`·`run_sql`·`my_table_access`, 신원 서명 검증·판단 기록에 SQL), 화면용 `/console/tables*` ③ 커넥터 `dp_tables`, **[데모] 데이터 조회 (SQL)** ④ 포털 **데이터 플랫폼 (MOCK)** 메뉴(`DataPlatform.tsx`): 테이블 탭(CSV 올리기·내려받기, 행·컬럼 고치기, 컬럼·권한, 사용자별 조회 시험, 처음 상태로), 기존 인사·영업·고객 화면은 '고정 서비스 데이터' 탭으로 ⑤ 기본 테이블 3개(`voc_tickets`, `site_equipment`, `contracts`) ⑥ `tests/unit_dp_tables.py` | 단위 66개 통과, 브라우저로 CSV → 권한 → 조회 시험 확인, 커넥터 도구를 사용자별 직접 호출해 권한 확인. **GPT 키 만료로 에이전트 대화는 미확인**(#5 에서 확인) |
| 5 | "예시들이 비전문가가 이해하기 어렵다. 인사정보 분석 에이전트도 넣고, 필요한 mock data 를 데이터 플랫폼에" | ① **인사 테이블 6개**(`인사_부서·직원·근태·휴가·급여·평가`, 한글 테이블·컬럼 이름, 가상 회사 5개 부서·37명, 부서A 에 초과근무 증가·연차 미사용·퇴사 흐름) + 권한(명부 누구나·근태/연차 우리 부서만·연봉/평가 본인만·인사 담당 전부) ② **[데모] 인사정보 분석**(`HR_PROMPT`) ③ 기본 테이블을 **이름별로** 한 번만 만들게 변경(이미 만들어진 저장소에도 새 기본 테이블이 생김, 지운 것은 되살리지 않음) ④ 플레이그라운드 예시 '인사 데이터 분석' 5개 ⑤ 데이터 화면 숫자 표시: 만 미만은 쉼표 없음(연도가 2,026 으로 보이던 문제) ⑥ 프롬프트 보완: 첫 실행에서 본인 2년치 연봉을 '2명 평균'으로 답함 → 최근 연도·`count(DISTINCT 사번)`·본인 행만 보이면 통계 금지 | 단위 79개 통과. 별도 포트 인스턴스에서 **실제 GPT** 로 확인: 플레이그라운드 12회 모두 알맞은 에이전트 선택, 사용자별 답이 직접 계산한 값과 일치. E2E 전체는 미실행 |
| 6 | "개발한 내용을 docs 에 저장. README 는 핵심·문서 안내·실행 방법만 간결하게" | README(약 660줄)의 상세를 `docs/` 로 옮김: `USER_GUIDE.md`, `DATA_PLATFORM_MOCK.md`, `RUNNING.md`, `MCP_SERVER.md`. `SCENARIO_GAP.md` 신규. README 는 핵심 5가지 + 실행 3단계 + 문서 안내 표. 이 파일·SDS·SRS 갱신 | 문서만 변경 (코드의 README 절 참조 3곳 수정) |
| 7 | (2026-11-29) "보안 담당자 하나 추가. 모든 에이전트와 모든 커넥터 등 다 접근이 가능한 사람" | ① 역할 `security`(보안 담당자)와 테스트 사용자 `security`(정보보호팀) ② `policy.py`: `can_see_all`(관리자·보안 담당자 = 전체 조회), `is_security`(역할·부서 도구 규칙 미적용), 플레이그라운드에서 승인 전 에이전트 시험 ③ 관리 API 의 조회(GET)는 보안 담당자에게도 열고 변경은 관리자만 (`governance`·`users`·`connectors`·`runs`·`schedules`·`webhooks`·`mcp_connections`) ④ MOCK 데이터 플랫폼: IAM 역할 `security_officer` = 다섯 서비스 전체 열람 (HR-5·SALES-5·DOC-3·CUS-4, 범용 테이블 전체) ⑤ 포털·Streamlit: 관리 화면을 조회 전용으로 표시 ⑥ 문서 | 단위 테스트 73 + 87개 통과, 임시 DB 로 API 36항목 확인, 포털 빌드 통과. **실제 GPT 로 묻는 E2E·화면 테스트는 돌리지 않음**(A23). 범위 결정은 내 판단: 변경·승인 권한은 넣지 않음, 쓰기 도구 실행과 데이터 전체 열람은 넣음 → B9 |

| 8 | (2026-11-29) "streamlit 화면은 이제 필요 없어" | Streamlit 화면 제거: `frontend/`(12개 파일), `run_frontend.ps1`, `tests/ui_smoke.py` 삭제. `run_all.py` 에서 Streamlit 서비스와 `--no-streamlit` 제거, `requirements.txt` 에서 streamlit 제거. 백엔드·포털 코드는 변경 없음. 문서(README·RUNNING·USER_GUIDE·DATA_PLATFORM_MOCK·SDS·SRS·GOVERNANCE)를 포털 + API 기준으로 고침. **화면이 없어진 기능**: 에이전트 채팅(실행 전 승인 상자·파일 내려받기·👍/👎 포함), 멀티 에이전트, 스케줄, 웹훅, 커넥터, 대시보드, 관리자 탭 6개, MOCK 데이터 플랫폼 시험 화면(IAM 편집) — 모두 API 는 그대로 | `unit_governance` 73·`unit_dp_tables` 87 통과, `run_all.py` 컴파일 확인. 서버를 띄운 확인은 하지 않음 |

| 9 | (2026-11-29) "포털에는 아래 4가지 기능은 있어야 되는 거 아냐?" (채팅 / 멀티 에이전트 / 스케줄·웹훅·커넥터 / 대시보드·관리자) | ① 포털 화면 7개: `Chat.tsx`(스트리밍·중단·실행 전 승인 상자·도구 내역·파일·👍/👎·실행 추적), `MultiAgent.tsx`(협업 과정·이어서 묻기), `Schedules.tsx`, `Webhooks.tsx`(토큰 1회 표시·시험 실행·수신 이력), `Connectors.tsx`(등록 요청·승인·허용 주소·도구 검토), `Dashboard.tsx`(지표·SVG 차트), `Admin.tsx`(탭 6개). 공통 `components/Chat.tsx`·`Charts.tsx`, 타입 `lib/api.ts` ② 메뉴를 4개 묶음(사용 / 만들기·자동화 / MCP / 관리)으로, 보안 담당자는 관리 화면 조회 전용 ③ 백엔드: 스트리밍이 끊겨도(중단) 그때까지 쓴 토큰을 감사 기록에 남김(A17), 정리 중 오류가 나도 세션을 닫게 `streaming.py` 보강 ④ 테스트 `web_e2e_screens.py` 신규, `web_e2e.py` 메뉴 찾기 보정 ⑤ 문서 갱신 | `web_e2e_screens` 48·`web_e2e` 33·단위 73+87 통과 (임시 인스턴스 :8010, SQLite, 실제 GPT). 사용자의 PostgreSQL 백엔드로는 돌리지 않음 |

| 10 | (2026-11-29) "채팅도 마크다운으로 나오게" | 답변의 표가 `\| a \| b \|` 글자 그대로 보이던 것: `Md`(`components/Common.tsx`)에 remark-gfm 4.0.1 추가(표·취소선·할 일 목록·자동 링크), 모양 `components/markdown.css`(표 테두리·코드 블록·인용·제목 크기, 넓은 표는 말풍선 안에서 가로 스크롤). 스케줄·웹훅의 결과 미리보기도 `Md` 로. 사용자가 입력한 글은 그대로 표시 | 임시 인스턴스에서 실제 답변으로 확인 (제목·표·오른쪽 정렬·목록·취소선·할 일 목록·코드·인용·링크) |

<!-- 다음 세션은 여기에 "### Session N — YYYY-MM-DD" 로 추가 -->

---

## 2. 설계 결정과 이유

| 결정 | 이유 | 바꿀 때 영향 |
|---|---|---|
| **Chat Completions API + function calling** 사용 (Responses API 아님) | 가장 널리 호환됨. Azure OpenAI·사내 프록시·OpenAI 호환 서버에서도 `GPT_BASE_URL`만 바꾸면 동작 | `runtime.py`만 수정 |
| **메시지를 OpenAI 형식 그대로 DB 저장** (`role`, `content`, `tool_calls`, `tool_call_id`) | 대화를 다시 불러올 때 변환 없이 그대로 재생할 수 있음. 도구 호출 이력이 끊기지 않음 | 저장 형식을 바꾸면 `Message.to_openai()`와 프론트 `render_messages()`도 수정 |
| **도구는 코드 레지스트리(`@tool`)** 로 등록, 에이전트는 도구 이름만 참조 | 도구 실행에는 보안·검증이 필요하므로 코드 리뷰를 거치게 함. 화면에서는 고르기만 함 | — |
| **temperature는 선택값(null 허용)** | gpt-5 계열 추론 모델은 temperature 지정을 거부할 수 있음. null이면 API에 보내지 않음 | — |
| **reasoning_effort를 에이전트별 필드로 둠**(기본 `none`, null이면 보내지 않음) | gpt-6-luna는 도구를 쓸 때 `none`이 필수이고, gpt-4.x는 이 인자를 보내기만 해도 거부함. 모델마다 달라서 전역 설정 하나로는 해결되지 않음 | Responses API로 옮기면 추론과 도구를 함께 쓸 수 있음(SDS §13) |
| **간이 마이그레이션**(`init_db`가 없는 nullable 컬럼만 추가) | 기존 DB와 데이터를 지우지 않고 컬럼을 추가하기 위함. Alembic 도입 전까지의 임시 방편 | NOT NULL 컬럼, 타입 변경, 컬럼 삭제가 필요해지면 Alembic 도입 |
| **도구 실패 시 예외 대신 `ERROR: ...` 문자열을 모델에 전달** | 모델이 인자를 고치는 등 스스로 복구할 기회를 줌 | — |
| **채팅 API는 동기식**(응답 완성 후 반환) | MVP 단순화. 스트리밍은 백로그 | 스트리밍 도입 시 SSE 엔드포인트를 추가하고 프론트 수정 |
| **SQLite 기본, PostgreSQL 선택** (`DATABASE_URL`) | 설치 없이 바로 실행. PostgreSQL 은 시작 시 DB·테이블 자동 생성. Prisma 는 Node.js용이라 제외 | 마이그레이션 도구(Alembic) 미도입 — nullable 컬럼 추가만 자동. 이름·타입 변경 시 수동 또는 Alembic 도입 |
| **프론트는 백엔드 REST만 호출**(DB 직접 접근 없음) | 나중에 React 등으로 교체하거나 외부 시스템과 연동할 때 백엔드를 그대로 재사용 | — |
| **인증은 API 키(SHA-256 해시 저장)**, SSO는 나중에 | SSO 방식이 정해지지 않았음. `security.get_current_user`만 바꾸면 되도록 격리 | SSO 도입 시 이 함수만 교체 |
| **권한 판단은 `policy.py`에만** | 규칙이 흩어지면 누락이 생김. 라우터·도구는 policy 함수를 호출만 함 | 규칙 변경 시 policy + `tests/unit_governance.py` 수정 |
| **도구는 요청자 권한으로 실행** (`context.tool_context`) | 에이전트를 공유해도 요청자가 볼 수 없는 문서는 도구로도 못 보게 하기 위함 | 도구 함수 시그니처를 바꾸지 않으려고 contextvar 사용 |
| **볼 수 없는 리소스는 403 대신 404** | 존재 여부 자체를 숨김 | — |
| **감사 로그에 본문 미저장, FK 없음** | 개인정보 최소화. 사용자를 지워도 기록 유지 | 본문이 필요하면 별도 보관 정책 수립 후 추가 |
| **개인정보 마스킹은 저장·전송 전에** | 원본이 DB·외부 API 어디에도 남지 않게 함. 사용자 원문도 마스킹된 채 저장됨 | — |
| ~~표준 문서는 llms.txt + frontmatter~~ → **문서도 데이터 플랫폼에서만** (v0.7) | 사용자 원칙: 플랫폼은 데이터·문서를 저장하지 않음. 올리기는 사람이 데이터 플랫폼에서, 에이전트는 커넥터로 검색 | 실제 데이터 플랫폼이 생기면 `dp_docs` 커넥터 주소만 바꿈 (API 형태가 다르면 도구 이름·인자 확인) |
| **에이전트 문서 범위는 플랫폼 설정, 실행 시 인자 고정** | '이 에이전트가 무엇을 참고하나'는 에이전트 제작자의 결정이라 플랫폼 몫. 모델이 범위를 넓히지 못하게 런타임이 덮어씀. 볼 수 있는지는 여전히 데이터 플랫폼 판단 | 매개변수 이름 `collections` 규약에 의존 |
| ~~도구 위험 등급 high = 관리자만 부착~~ → **도구별 사용 권한(역할·부서·중지)** (v0.3) | 실제 요구는 "누가 실행할 수 있나"(관리자만, 부서A만). 위험 등급은 참고 라벨로 남김 | — |
| **도구 권한은 요청자 기준, 권한 없는 도구는 모델에 제공하지 않음** | 모델이 쓸 수 없는 도구를 알면 호출 시도·환각이 생김. 그래도 호출하면 실행하지 않고 감사 기록 | — |
| **관리자도 부서 전용 도구는 실행 불가** | 관리 권한과 데이터 접근 권한 분리(최소 권한). 관리자는 정책을 바꿀 수는 있음(감사 기록) | 운영 요구에 따라 `policy.tool_denial_reason`에서 조정 |
| **제작자는 본인이 실행 가능한 도구만 부착**, 관리자는 모두 부착, 이미 붙은 도구는 유지 | 제작자가 남의 부서 데이터 도구를 에이전트로 우회 노출하지 못하게 함 | — |
| **도구 권한·토큰 한도는 DB 정책** (코드는 초기값만) | 배포 없이 관리자가 즉시 변경, 변경 이력 감사 | `governance_store.py` |
| **라우팅은 LLM 1회 + 강제 함수 호출(`select_agent`, agent_id enum)** | 후보 밖 ID를 고를 수 없고 응답 형식이 고정됨. 임베딩 검색보다 설명·권한 맥락을 함께 판단 가능 | 에이전트가 수백 개가 되면 `ROUTER_MAX_CANDIDATES` 앞단을 키워드 → 임베딩 검색으로 교체 |
| **라우터에 '이 사용자에게 제외되는 도구'를 알려줌** | 모르면 권한 밖 데이터 에이전트를 골라 빈 답을 내거나 엉뚱한 에이전트로 우회. 알려주면 "권한 없음"으로 정직하게 미실행 | 실행 단계에서도 도구 권한을 다시 강제(이중 방어) |
| **스케줄은 소유자 권한으로, 실행 시점마다 재확인** | 등록 후 권한이 바뀌거나 퇴사해도 안전 | — |
| **관리자도 남의 스케줄 내용·결과는 못 봄 (사용/중지·삭제만)** | 대화 본문 비공개 원칙 유지. 관리자는 통제만 | — |
| **스케줄 실행기는 백엔드 내부 스레드 + 조건부 UPDATE 선점** | 별도 인프라 없이 동작, 다중 워커여도 중복 실행 방지 | 운영 규모가 커지면 작업 큐(Celery·Temporal 등)로 |
| **개인별 권한은 별도 테이블, 우선순위 고정** (중지 > 개인 차단 > 개인 허용 > 역할·부서) | 긴급 차단이 어떤 예외보다 우선해야 함 | `policy.tool_denial_reason` |
| **커넥터 도구를 내장 도구와 같은 `REGISTRY`에 동적 등록** | 권한·감사·라우팅·화면을 새로 만들 필요 없이 그대로 적용됨 | 순회는 항상 `list(REGISTRY.items())` 복사본으로 (실행 중 추가·삭제) |
| **커넥터 비밀값은 환경변수 이름만 저장** | DB 유출 시에도 토큰이 새지 않음. 토큰 교체는 환경변수만 바꾸고 재시작 | 비밀 관리 시스템(Vault 등) 도입 시 `build_headers`만 수정 |
| **OpenAPI는 GET만 기본, 쓰기는 명시적 허용 + high + 관리자만** | 명세만 넣었는데 데이터 변경 API가 에이전트에 열리는 사고 방지 | — |
| **MCP는 호출마다 연결·종료** | 상태 없이 단순, 서버 재시작에도 강함 | 호출량이 많아지면 커넥터별 연결 풀 |
| **동기화 실패해도 등록은 성공 (status=error)** | 대상 시스템이 잠시 내려가 있어도 설정을 잃지 않음. 마지막 성공 결과(tools_cache)로 재시작 시 등록 | — |
| **데이터 접근 권한은 데이터 플랫폼이 판단, 플랫폼은 서명 신원만 전달** | 사용자 요청. 권한 원천을 한 곳(데이터 쪽)에 두어야 권한이 어긋나지 않음. 일반 헤더는 위조 가능해서 HMAC 서명 토큰 사용(120초) | 데이터 플랫폼이 정해지면 JWKS(비대칭) 또는 OAuth 토큰 교환으로 `identity.sign`·`build_headers`만 교체 |
| **멀티 에이전트 = supervisor(agents-as-tools) 패턴**: 오케스트레이터 LLM + `call_agent` 함수 1개 | 기존 `run_agent`·권한·감사를 그대로 재사용. 앞 결과를 다음 작업 지시에 넣는 순차 협업과 독립 작업 동시 호출을 모델이 결정. 고정 순서 워크플로보다 요청 다양성에 강함 | 정해진 업무 절차는 별도 '워크플로 정의'로 추가 가능 |
| **위임 깊이 1, 한 번에 맡긴 작업은 동시 실행** (v0.8) | 순환·비용 폭주 방지는 유지. 독립 작업은 위임마다 자기 DB 세션·스레드로 동시에(`ORCH_MAX_PARALLEL` 기본 4). SQLite 는 동시 쓰기에 약해 항상 순차 | 토큰 한도는 위임마다 확인하므로 동시 실행 시 한도를 조금 넘을 수 있음 |
| **실행 엔진 = 이벤트 생성기 하나** (`agent_events` / `orchestrate_events`) | 스트리밍·비스트리밍·승인 후 이어서 실행·추적이 같은 루프를 쓰게 해 동작 차이를 없앰. `run_agent`는 이벤트를 끝까지 소비만 함 | 생성기는 이벤트마다 다른 스레드에서 재개될 수 있어 `tool_context`는 도구 1건 실행 동안만 설정 |
| **실행 전 사람 승인 = 플랫폼이 도구 호출을 보류** | GPT API 기능이 아님. 모델이 낸 도구 호출을 실행하지 않고 저장 → 사람이 승인하면 실행해 tool 메시지로 붙이고 이어서 모델 호출. 승인할 사람이 없는 실행(스케줄·위임)은 모델에게 그 도구를 아예 보여주지 않음(block), 웹훅은 생성 시 선택(allow) | 멀티 에이전트 위임 중 승인은 미지원 (안내 후 채팅에서 직접) |
| **실행 추적은 본인 전체·관리자 메타데이터** | 도구 인자·결과에 업무 데이터가 들어감 → 대화 본문 비공개 원칙과 같게. 피드백 의견은 개선 목적이라 관리자에게 공개(화면에 안내) | — |
| **커넥터 등록 = 요청 → 다른 관리자 승인, 도구 설명은 지문으로 검토** | 사내 시스템 연결은 영향이 커 2인 통제. 도구 설명은 모델에게 그대로 들어가므로 설명 변경(도구 오염)도 검토 대상. 승인 전에도 기능 목록은 미리 읽어 승인자가 보게 함(허용 주소만) | 기존 커넥터(승인 도입 전)는 승인으로 간주하고 다음 동기화 때 지문 기준선 기록 |
| **오케스트레이션 이력은 별도 테이블(`orchestrations.messages` JSON)** | `conversations.agent_id`가 NOT NULL이고 SQLite는 컬럼 제약 변경이 어려움. 숨은 '오케스트레이터 에이전트'를 만들면 목록·권한 곳곳에서 예외 처리 필요 | Alembic 도입 시 통합 검토 |
| **스케줄·웹훅은 `multi_agent.execute` 하나로 실행** | 실행 경로가 하나여야 권한·한도·감사 누락이 없음 | — |
| **웹훅은 토큰 인증(해시 저장), 소유자 권한 실행, 이벤트는 '데이터'로만** | 외부 시스템엔 사용자 로그인이 없음. 토큰 = 소유자 권한 일부 위임이므로 생성은 제작자 이상, 한도·크기 제한. 이벤트 본문의 프롬프트 주입 방지 | 운영 시 발신 IP 제한·HMAC 본문 서명 추가 |
| **mock 식별(`X-User`) + 외부 연동 키 병행** | 사용자 요청(테스트에선 인증 불필요). SSO 교체 시 `get_current_user`만 변경. 외부 시스템 연동용 키는 운영에도 필요 | `AUTH_MODE=api_key`로 mock 비활성 |
| **기존 에이전트는 관리자 소유·public으로 이관** | 거버넌스 도입 전에는 모두가 쓸 수 있었으므로 동작을 유지 | — |

---

## 3. 코드 지도: 무엇을 고치려면 어디를 보나

```
agent_platform/
├─ backend/app/        백엔드 (FastAPI)
│  ├─ main.py             앱 생성, 라우터 등록, /app(포털)·/mcp 연결
│  ├─ routers/            users · agents · conversations · orchestrations · routing · schedules · webhooks ·
│  │                      connectors · governance · runs · files · playground · mcp_connections
│  ├─ runtime.py          에이전트 실행 루프 (토큰 한도 → 마스킹 → GPT ↔ 도구 → 감사·추적)
│  ├─ multi_agent.py      멀티 에이전트 (오케스트레이터 → 위임 → 종합). 스케줄·웹훅 공통 실행 경로
│  ├─ orchestrator.py     후보 에이전트 목록, 단일 에이전트 라우팅(/route)
│  ├─ connectors.py       커넥터 (MCP·OpenAPI 기능 발견 → 도구 등록, 호출 대행)
│  ├─ identity.py         요청자 신원 서명 토큰 (데이터 플랫폼이 검증)
│  ├─ mcp_server.py · mcp_oauth.py   에이전트를 MCP 서버로 제공, OAuth 인가 서버
│  ├─ scheduler.py · webhooks.py · streaming.py · files.py
│  ├─ security.py · policy.py · governance_store.py · guardrails.py · audit.py
│  ├─ db.py · schemas.py · config.py · context.py · manage.py
│  └─ tools/              도구 레지스트리, 기본 도구, 파일 도구 (업무 데이터 도구는 커넥터로)
├─ web/                포털 (React + Vite + Ant Design). 빌드본 web/dist 를 백엔드가 /app/ 에서 내줌
│  └─ src/pages/          Login · Chat · MultiAgent · Playground(+ playgroundExamples.ts) · Agents · Schedules · Webhooks · Connectors ·
│                         Approvals · Connections · Users · Dashboard · Admin · DataPlatform(범용 테이블) · MockData(고정 서비스 데이터)
│     src/components/     Common(마크다운·실행 기록) · Chat(말풍선·입력칸·피드백) · Charts(SVG 차트)
├─ mock_systems/       MOCK 사내 시스템
│  ├─ data_platform.py    MOCK 데이터 플랫폼 (:9203): 인사·영업·문서·고객 + 범용 테이블 API, 시험 콘솔 API
│  ├─ dp_tables.py        범용 테이블 저장·권한 적용·읽기 전용 SQL
│  ├─ dp_docstore.py      문서 저장·조각 검색
│  ├─ data_platform_iam.json   사용자 권한(IAM) 기본 시나리오
│  ├─ data_platform_seed/      기본 문서·기본 테이블(tables/tables.json + *.csv)
│  ├─ data_platform_store/     화면에서 넣거나 바꾼 데이터 (git 제외)
│  ├─ itsm_mcp_server.py (:9201) · access_control_api.py (:9202) · mock_llm.py (:9204)
│  └─ setup_demo.py · send_event.py · run_mock_systems.py
├─ tests/              단위(unit_*)·API E2E(e2e_*)·포털 화면(web_e2e, web_e2e_screens)
├─ docs/               문서 (안내는 README)
└─ run_all.py · run_all.cmd · restart.cmd · run_backend.ps1 · run_web.ps1 · build_web.ps1
```

| 하고 싶은 일 | 파일 |
|---|---|
| MOCK 데이터 플랫폼 범용 테이블 (저장·CSV·권한·SQL) | `mock_systems/dp_tables.py` → `TableStore`(`import_csv`, `query`, `seed`), 권한 `clean_policy`·`view_for`·`row_visible`·`apply_view`. API 는 `data_platform.py` 의 `/tables/*`(에이전트용)·`/console/tables*`(화면용) |
| 기본 테이블·인사 예시 데이터·권한 | `mock_systems/data_platform_seed/tables/tables.json`(이름표·컬럼 설명·권한) + `*.csv`. 고치면 `tests/unit_dp_tables.py` 기대값과 플레이그라운드 예시 답도 함께 |
| 데모 에이전트·데모 커넥터 (프롬프트 포함) | `mock_systems/setup_demo.py` → `CONNECTORS`, `AGENTS`, `SQL_PROMPT`·`HR_PROMPT`. 이미 있는 에이전트는 고치지 않으므로 프롬프트를 바꾸면 그 에이전트를 지우고 다시 실행 |
| 포털의 데이터 플랫폼 (MOCK) 화면 | `web/src/pages/DataPlatform.tsx`(테이블 탭), `MockData.tsx`(고정 서비스 데이터 탭). 고친 뒤 `build_web.ps1` |
| 플레이그라운드 예시 질문 | `web/src/pages/playgroundExamples.ts` (적어 둔 결과는 실제로 돌려 확인한 값. 문장이나 데이터를 바꾸면 다시 돌려 본다) |
| 새 도구 추가 | `backend/app/tools/` (새 파일이면 `tools/__init__.py`에 import 추가, `risk`와 기본 권한 `roles`·`departments` 지정, 데이터를 바꾸면 `Tool.writes=True`). 업무 데이터 도구는 플랫폼에 만들지 말고 데이터 플랫폼 커넥터로 |
| 도구 권한 판단 규칙 변경 | `backend/app/policy.py` → `tool_denial_reason`, `can_attach_tool` |
| 도구 권한·토큰 한도 저장 방식 | `backend/app/governance_store.py` |
| 테스트 사용자·데모 에이전트 | `backend/app/security.py` → `PERSONAS`, `DEMO_AGENTS` (새 데모는 목록에 추가하면 다음 시작 때 1회 생성) |
| 라우팅 판단 방식(후보·프롬프트·모델) | `backend/app/orchestrator.py` → `router_candidates`, `ROUTER_PROMPT`, `choose_agent` |
| 멀티 에이전트(오케스트레이터 프롬프트·한도·위임 처리) | `backend/app/multi_agent.py` → `ORCH_PROMPT`, `orchestrate`, `_delegate`, `execute`. 화면 `web/src/pages/MultiAgent.tsx` |
| 웹훅(수신 검사·프롬프트 구성·실행) | `backend/app/routers/webhooks.py` → `receive`, `backend/app/webhooks.py` → `build_prompt`, `run_event`. 화면 `web/src/pages/Webhooks.tsx` |
| 하위 시스템에 보내는 요청자 신원 | `backend/app/identity.py`, `connectors.build_headers` |
| 데이터 권한 시나리오(MOCK) | `mock_systems/data_platform.py`(정책 함수 `hr_fields`, `sales_scope`, `doc_check`, `customer_grant`), 사용자 권한 `mock_systems/data_platform_iam.json`(기본) / 화면에서 고친 권한 `data_platform_store/iam.json` |
| MOCK 데이터 플랫폼 시험 콘솔 | API `data_platform.py` → `console_*`(`/console/*`). 화면은 없음(Swagger `:9203/docs`) |
| 스케줄 주기 종류·실행 방식 | `backend/app/scheduler.py` → `compute_next_run`, `run_schedule` |
| 개인별 권한 저장 | `backend/app/governance_store.py` → `user_overrides`, `set_user_override` |
| 대시보드 지표 추가 | 백엔드 `routers/governance.py` → `dashboard`, 화면 `web/src/pages/Dashboard.tsx`(차트는 `components/Charts.tsx`) |
| 새 화면 추가 | `web/src/pages/` 에 페이지 추가 → `App.tsx` 의 메뉴(`items`)·`Routes` 에 등록, 호출·타입은 `lib/api.ts` → `build_web.ps1` |
| 커넥터 유형 추가 (예: GraphQL, DB) | `backend/app/connectors.py` → `discover_*`·`call_*` 추가, `sync`·`_make_func` 분기, 스키마 `ConnectorType` |
| 커넥터 도구 기본 권한 규칙 | `connectors.register` (쓰기 도구 = high·관리자·실행 전 승인, 검토 전 도구는 등록 안 함) |
| MOCK 사내 시스템 | `mock_systems/` (등록은 `setup_demo.py`, 이벤트 발송은 `send_event.py`) |
| 에이전트 실행 방식 변경(루프, 파라미터, 기록) | `backend/app/runtime.py` → `agent_events()`(이벤트 생성기), `run_agent()`(소비), `model_turn()`(모델 호출·스트리밍 조립) |
| MCP 서버 (도구·인증·제한) | `backend/app/mcp_server.py`(도구 `TOOLS`, `_run`), OAuth `backend/app/mcp_oauth.py`(`PlatformOAuthProvider`, 로그인 화면 `router`), 연결 `main.py`(경로별 `Route`, lifespan `session_manager.run()`), stdio `backend/mcp_stdio.py` |
| GPT 없이 시험 | `mock_systems/mock_llm.py` (규칙: 계산식 → calculator, '워드'·'엑셀' → 파일 도구, call_agent·select_agent 응답) |
| 실행 추적·피드백 | 기록 `runtime.agent_events`·`multi_agent.orchestrate_events`(`events` 목록), 조회 `routers/runs.py` (`PRIVATE_KEYS` = 관리자에게 숨길 항목), 화면 `components/Chat.tsx` → `RunFooter` |
| 실행 전 승인 | 판단 `runtime.toolset`(approval 모드 ask·block·allow), 결정 `runtime.decide_approval`, API `routers/conversations.py` → `decide`, 화면 `web/src/pages/Chat.tsx` 의 승인 상자. 도구 기본값 `Tool.writes` |
| 스트리밍 응답 | `backend/app/streaming.py` → `stream_events` (SSE). 포털 쪽 SSE 읽기는 `web/src/lib/sse.ts` |
| 커넥터 승인·허용 주소·도구 검토 | `backend/app/routers/connectors.py`(`approve`·`reject`·`tools/review`·`allowed-hosts`), `connectors.check_hosts`·`review_status`·`tool_hash`, 화면 `web/src/pages/Connectors.tsx` |
| API 엔드포인트 추가·변경 | `backend/app/routers/*.py` (새 라우터는 `main.py`에 등록), 요청·응답 형식은 `schemas.py` |
| 권한 규칙 변경 | `backend/app/policy.py` + `tests/unit_governance.py` |
| 인증 방식 변경(SSO) | `backend/app/security.py` → `get_current_user` |
| 마스킹 패턴 추가 | `backend/app/guardrails.py` → `PII_PATTERNS` |
| 감사 로그 항목 추가 | 해당 라우터·도구에서 `audit.record(...)` 호출 (도구·루프 안에서는 `commit=False`) |
| 문서 추가 (시연용 기본 문서) | `mock_systems/data_platform_seed/<컬렉션>/*.md` (frontmatter: title, classification, departments). 사람이 올리는 문서는 포털 `:9203/portal` |
| 문서 검색 방식 (MOCK) | `mock_systems/dp_docstore.py` → `chunk`, `score`, `DocStore.search` |
| 문서 올리기·열람 규칙 (MOCK) | `mock_systems/data_platform.py` → `can_upload`, `doc_check` |
| 에이전트 문서 범위 적용 | `backend/app/runtime.py` (system 안내 + `collections` 인자 고정), 화면 `web/src/pages/Agents.tsx` |
| 데이터 플랫폼 연동 | 커넥터 등록(`identity_secret_env`) + `config.DOCS_CONNECTOR` |
| DB 테이블·컬럼 변경 | `backend/app/db.py`. nullable 컬럼 추가는 재시작만 하면 자동 반영되고, 그 외 변경은 `backend/agent_platform.db` 삭제 후 재시작(데이터 삭제됨) |
| 환경변수·기본값 | `backend/app/config.py` |
| 화면 수정 | `web/src/pages/*.tsx`, 공통은 `web/src/lib/`(`api.ts`, `auth.tsx`, `sse.ts`). 고친 뒤 `build_web.ps1` |
| 백엔드 호출 함수·응답 타입 추가 | `web/src/lib/api.ts` |

---

## 4. 지켜야 할 규칙 (AI에게도 전달할 것)

1. **API 키는 `GPT_API` 환경변수에서만 읽습니다.** 코드, 문서, 로그에 키를 쓰지 않습니다.
2. **DB 메시지는 OpenAI 메시지 형식을 유지합니다.** `assistant`(tool_calls 포함) 다음에는 반드시 같은 `tool_call_id`를 가진 `tool` 메시지가 이어져야 합니다. 순서가 깨지면 다음 호출에서 OpenAI가 400을 반환합니다.
3. **도구 함수는 문자열이나 JSON 직렬화 가능한 값을 반환합니다.** 예외는 `Tool.run()`이 잡아 `ERROR:` 문자열로 바꿉니다.
4. **에이전트의 `tools`에는 레지스트리에 있는 이름만 허용합니다**(`routers/agents.check_tools`).
5. **포털은 `web/src/lib/api.ts`(스트림은 `lib/sse.ts`)를 통해서만 백엔드를 호출합니다.**
6. **기능을 바꾸면 `tests/`도 함께 갱신하고**, §5 검증 루틴을 통과시킵니다.
7. **문서 동기화**: API·DB·설정을 바꾸면 `docs/SDS.md`를, 요구사항 상태가 바뀌면 `docs/SRS.md`를, 통제 항목이 바뀌면 `docs/GOVERNANCE.md`를 갱신합니다. 화면·사용법은 `docs/USER_GUIDE.md`, MOCK 데이터·권한은 `docs/DATA_PLATFORM_MOCK.md`, 실행 방법·환경변수·테스트는 `docs/RUNNING.md`에 씁니다. **README 는 핵심·실행 방법·문서 안내만 두고 짧게 유지합니다** (상세를 README 에 다시 쌓지 않습니다).
8. **새 엔드포인트에는 반드시 인증 의존성**(`get_current_user` 또는 `require_roles`)을 붙입니다. 예외는 `/health`, `/auth/personas`(mock), 그리고 토큰으로 인증하는 `/hooks/{id}`입니다.
13. **데이터·문서를 플랫폼에 저장하지 않고, 데이터 접근 권한(행·항목·문서)을 플랫폼에 새로 만들지 않습니다.** 에이전트가 쓰는 데이터·문서는 모두 데이터 플랫폼(MOCK: `mock_systems/`)에서 가져옵니다. 데이터 플랫폼 커넥터에는 `identity_secret_env`를 지정하고 플랫폼 도구 권한은 비워 둡니다. 하위 시스템의 거부를 우회하는 로직·프롬프트를 넣지 않습니다.
14. **실행 경로는 하나로**: 스케줄·웹훅 등 새 트리거는 `multi_agent.execute`를 호출합니다. 에이전트 실행을 직접 구현하지 않습니다. 사람이 지켜보지 않는 트리거는 `approval="block"`(기본)으로 실행합니다.
15. **실행 이벤트 생성기 안에서 contextvar 를 yield 를 사이에 두고 유지하지 않습니다.** 스트리밍 응답은 이벤트마다 다른 스레드에서 재개됩니다 (`tool_context`는 `execute_tool` 안에서만 설정·해제).
9. **권한 판단은 `policy.py` 함수로만 합니다.** 라우터에 `if user.role == ...`을 직접 쓰지 않습니다.
10. **사내 데이터를 다루는 도구는 `require_tool_context().user`로 권한을 확인**하고, 열람·거부를 `audit.record(..., commit=False)`로 남깁니다. 부서·역할 단위 제한은 도구 안에 쓰지 말고 `@tool(roles=..., departments=...)` 기본값과 관리자 정책으로 처리합니다.
11. **감사 로그와 응답에 원본 개인정보·API 키·대화 본문을 넣지 않습니다.**
12. **`backend/initial_admin_key.txt`, `*.db`는 커밋하지 않습니다**(`.gitignore`).

---

## 5. 검증 루틴 (완료 기준)

```powershell
# 1) MOCK 시스템 + 백엔드 실행 (별도 터미널 2개)
.\.venv\Scripts\python.exe mock_systems\run_mock_systems.py
$env:MOCK_ACCESS_TOKEN = "mock-access-token"; $env:MOCK_DP_IDENTITY_SECRET = "mock-identity-secret"; .\run_backend.ps1
# 2) 테스트 (백엔드는 AUTH_MODE=mock, 기본값)
$env:PYTHONIOENCODING = "utf-8"
.\.venv\Scripts\python.exe tests\unit_governance.py    # 73개, 서버 불필요
.\.venv\Scripts\python.exe tests\unit_dp_tables.py     # 87개, 서버 불필요 (범용 테이블·인사 데이터·보안 담당자 전체 열람)
.\.venv\Scripts\python.exe tests\e2e_api.py            # 78개 (약 3~4분)
.\.venv\Scripts\python.exe tests\e2e_connectors.py     # 46개 (MOCK 시스템 필요, MOCK 시스템은 이 버전으로 재시작)
.\.venv\Scripts\python.exe tests\e2e_data_platform.py  # 64개 (MOCK 시스템 필요, 시작 시 MOCK IAM 초기화)
.\.venv\Scripts\python.exe tests\e2e_webhooks.py       # 25개
.\.venv\Scripts\python.exe tests\e2e_multi_agent.py    # 19개 (MOCK 데이터 플랫폼 필요)
.\.venv\Scripts\python.exe tests\e2e_runtime.py        # 38개 (추적·피드백·승인·스트리밍·동시 위임·웹훅 쓰기 차단)
$t = "tests"; .\.venv\Scripts\python.exe $t\e2e_mcp.py; .\.venv\Scripts\python.exe $t\e2e_portal.py   # MCP 61개, 포털 API 29개
.\build_web.ps1; .\.venv\Scripts\python.exe tests\web_e2e.py     # 포털 화면 33개 (Edge 브라우저, 백엔드 재시작 필요)
.\.venv\Scripts\python.exe tests\web_e2e_screens.py              # 포털 운영 화면 48개 (채팅·승인·멀티·스케줄·웹훅·커넥터·대시보드·관리자)
# 테스트끼리 zz_test_ 정리가 겹치므로 동시에 돌리지 말고 하나씩
# 3) 화면 확인: http://127.0.0.1:8000/app/ (포털)
```

모든 테스트가 `PASS`이고 종료 코드가 0이면 완료로 봅니다. E2E·화면 테스트는 `zz_test_` 접두어 사용자·에이전트를 만들었다가 지우고, 바꾼 도구 권한·토큰 한도를 원복합니다.

---

## 6. 겪은 함정과 해결법

| 증상 | 원인 | 해결 |
|---|---|---|
| PowerShell에서 `python -c "..."` 실행 시 `SyntaxError` | PowerShell 5.1이 네이티브 명령에 넘기는 인자의 큰따옴표를 깨뜨림 | 인라인 코드 대신 `.py` 파일로 만들어 실행 |
| 콘솔에 한글이 `����`로 출력 | Windows 콘솔 기본 코드페이지(cp949) | `$env:PYTHONIOENCODING = "utf-8"` (데이터 자체는 정상) |
| 테스트 파일 docstring에서 `SyntaxError: (unicode error)` | docstring 안의 Windows 경로 `tests\ui_smoke.py`의 `\u`가 유니코드 이스케이프로 해석됨 | docstring을 `r"""..."""`로 작성 |
| `AppTest.from_file("app.py")`가 파일을 못 찾음 | 상대경로가 호출한 스크립트 위치 기준으로 해석됨 | 절대경로 사용(`tests/ui_smoke.py` 참고) |
| `localhost` 헬스체크가 간헐적으로 실패 | 0.0.0.0은 IPv4 전용인데 `localhost`가 IPv6(::1)로 먼저 해석될 수 있음 | 프론트 기본 `BACKEND_URL`을 `http://127.0.0.1:8000`으로 지정 |
| Streamlit 첫 실행 때 이메일 입력 대기 | Streamlit 최초 실행 안내 프롬프트 | `--server.headless true` |
| `gpt-6-luna` + 도구 → 400 `Function tools with reasoning_effort are not supported ... set reasoning_effort to 'none'` | gpt-6-luna는 Chat Completions에서 도구를 쓸 때 `reasoning_effort=none`만 허용함 | 에이전트 `reasoning_effort`를 `none`으로 설정(기본값). 허용 값은 `none/low/medium/high/xhigh`(`minimal`은 거부) |
| gpt-4.x + `reasoning_effort` → 400 `Unrecognized request argument` | gpt-4.x는 이 인자를 지원하지 않음 | 에이전트 `reasoning_effort`를 "(보내지 않음)"(null)으로 설정 |
| 코드를 고친 직후 테스트가 이전 코드로 실행됨 | uvicorn `--reload`의 파일 변경 감지가 몇 초 늦음 | 수정 후 `/health` 응답이 바뀐 것을 확인하고 나서 테스트 실행 |
| 13자리 주문번호가 주민등록번호로 마스킹됨 | 처음 패턴이 "숫자 6 + 숫자 7"만 검사 | 앞 6자리가 YYMMDD 형식일 때만 매칭 (`guardrails.py`) |
| 한글에 붙은 주민번호를 못 잡음 | 정규식 `\b`는 한글을 단어 문자로 봄 | `\b` 대신 `(?<!\d)`, `(?!\d)` 사용 |
| 코드를 고치는 중에 `--reload`가 반쯤 작성된 코드로 재시작 | 여러 파일을 순서대로 수정하는 동안 감지됨 | 스키마·부트스트랩 같은 큰 변경은 백엔드를 멈춘 뒤 작업하고 다시 실행 |
| Streamlit 경고 `use_container_width will be removed` | Streamlit 1.66에서 폐기 예정 | `width="stretch"` 사용 |
| 백엔드는 떠 있는데 요청이 응답 없이 멈춤 | `--reload` 리로더는 포트를 잡고 있지만 워커가 import 오류(문법 오류 등)로 죽은 상태 | 백엔드 로그에서 Traceback 확인. 큰 수정 뒤에는 `python -m compileall -q backend\app` 먼저 실행 |
| `mcp` 2.x 에서 `from mcp.server.fastmcp import FastMCP` 실패 | 2.x에서 FastMCP → `MCPServer`(`mcp.server.mcpserver`)로 이름 변경 | `MCPServer`, 클라이언트는 `mcp.Client` + `streamable_http_client` |
| 테스트에서 `'"user": "user_a2"' in 결과` 실패 | FastAPI JSON 응답은 공백 없이 직렬화됨 (`"user":"user_a2"`) | 공백을 제거하고 비교 |
| 코드를 고쳤는데 응답에 새 필드가 없음 (`--reload` 미반영) | WatchFiles 감지가 누락·지연됨 (여러 번 재현) | 스키마 변경 후에는 백엔드를 직접 재시작하고 `/health`·응답 필드로 확인 |
| HTTP 헤더에 한글 부서명을 넣으면 오류 | HTTP 헤더는 latin-1만 허용 | `X-Forwarded-Department`는 URL 인코딩해서 보내고 받는 쪽에서 디코딩 |
| 화면에 `AttributeError: module 'api' has no attribute 'personas'` | 오래 떠 있던 Streamlit 프로세스는 `app.py`만 다시 실행하고, import한 `api.py`는 메모리의 옛 버전을 씀 | Streamlit 재시작. 재발 방지로 `app.py`에서 `api = importlib.reload(api)` |
| AppTest에서 radio·selectbox의 `.options`가 아이디가 아니라 표시 문구로 나옴 | `options`는 `format_func` 적용 결과 | 비교는 표시 문구로 하고, 선택은 `set_value(원래 값)`으로 |
| `try/except` 뒤의 `else:`를 `elif`로 바꾸면 SyntaxError | `try` 문의 `else`는 `if`의 else가 아님 | `else:` 블록 안에서 `if/else` 사용 |
| `python -I`로 실행한 스크립트에서 한글이 깨짐 | `-I`는 `PYTHONIOENCODING` 같은 환경변수도 무시함 | 한글 출력이 필요하면 `-I` 없이 실행 |
| 커넥터를 지우고 같은 이름으로 다시 등록했더니 도구 권한이 예전 값(부서A·부서B) | 커넥터 삭제 시 `tool_policies`·`user_tool_overrides` 행이 남고, `ensure_tool_policies`는 '없을 때만' 만들기 때문 | 삭제 시 `connectors.purge_policies`, 시작 시 삭제된 커넥터의 남은 행 정리. 테스트를 연속 2회 돌려야 드러남 |
| PowerShell에서 `function R(...)`로 만든 치환 함수가 아무 일도 안 함 | `R`은 PowerShell 기본 별칭(`Invoke-History`)이라 함수보다 먼저 해석됨 | 문서 일괄 치환은 Python 스크립트로. PowerShell 함수 이름은 별칭과 겹치지 않게 |
| FastAPI 하위 앱(`app.mount('/hr', hr)`)의 OpenAPI 명세 호출 주소 | 하위 앱 `/hr/openapi.json`은 `servers: [{"url": "/hr"}]`를 자동으로 넣음 | 커넥터가 명세 주소 기준 `urljoin`으로 `http://host/hr`을 호출 주소로 결정 — 별도 설정 불필요 |
| 새 데모 에이전트가 생긴 뒤 기존 라우팅 테스트 실패 | 라우터가 테스트 에이전트보다 더 알맞은 데모 에이전트(같은 기능)를 고름 — 정상 동작 | 테스트는 '특정 에이전트'가 아니라 '필요한 기능의 도구를 썼는지'로 판정 |
| 새로 만든 테스트 사용자가 첫 요청부터 토큰 한도 초과(429) | SQLite(AUTOINCREMENT 없음)는 삭제된 사용자의 id 를 다시 쓰고, 오늘 사용량은 감사 로그를 user_id 로 합산 → 옛 사용자의 사용량을 물려받음 | `tokens_used_today`가 계정 생성 시각 이후 기록만 합산. 감사 로그를 user_id 로 묶는 다른 집계(대시보드 사용자별)도 같은 영향 가능 → PostgreSQL 전환(D2) 때 시퀀스로 해결 |
| 코드 수정 직후 테스트가 옛 동작으로 실패 | `--reload` 재시작 전에 요청이 들어감 (`/health`는 옛 프로세스가 응답) | 수정 후 몇 초 기다리거나 백엔드 로그의 `Application startup complete` 확인 |
| PostgreSQL 로 띄웠는데 커넥터 등록이 '이미 있음'으로 나옴 (DB에는 0건) | 지난 세션의 SQLite 백엔드가 8000 포트에 남아 있었고, Windows 에서는 새 uvicorn 도 같은 포트에 '실행 중'으로 뜸. 부모를 꺼도 `multiprocessing spawn` 자식 프로세스가 포트를 계속 잡음 | 재시작 전 `Get-NetTCPConnection -LocalPort 8000` 과 `python.exe` 자식 프로세스까지 정리한 뒤 띄우기 |
| `DATABASE_URL` 로 접속 시 password 인증 실패 | 사용자 이름을 `postgresql` 로 적음 (기본 관리자 계정은 `postgres`) | 형식 `postgresql+psycopg://postgres:비밀번호@127.0.0.1:5432/DB이름` |
| 테스트 관리자가 쓰기 도구를 못 씀 ('허용 부서: 부서A') | 커넥터 기본 부서(`default_departments`)가 쓰기 도구에도 적용됨 (역할 admin + 부서A 둘 다 필요) | 쓰기 도구 권한은 도구 권한 화면에서 따로 조정. 테스트는 부서 제한을 풀고 실행 |
| uvicorn `--reload`가 변경을 감지했다고 출력했는데 계속 옛 버전(`/openapi.json` 버전) 응답 | Windows 에서 재시작이 끝나지 않거나 spawn 자식이 남음 | 버전 문자열로 확인하고, 안 바뀌면 uvicorn 부모·자식 프로세스를 모두 끄고 다시 실행 |
| `GPT_API` 키를 바꿨는데 계속 401 (`expired_secret_key`) | 키를 사용자 환경변수에 새로 넣어도, 이미 열려 있던 터미널·VSCode 와 거기서 띄운 서버는 예전 값을 갖고 있음. 시스템 환경변수에 예전 키가 남아 있는 경우도 있었음 | 새 터미널에서 `restart.cmd`. 확인: `[Environment]::GetEnvironmentVariable('GPT_API','User')` 와 `'Machine'` 을 둘 다 봄 |
| 스트리밍을 중간에 끊은 뒤 SQLite 백엔드의 모든 쓰기가 `database is locked` | 끊김 정리(GeneratorExit)에서 커밋이 실패하면 `events.close()` 가 예외를 내 `session.close()` 가 건너뛰어졌고, 그 세션이 잠금을 쥔 채 남음 | `streaming.py` 의 정리를 `try/finally` 로, 끊김 기록은 실패하면 rollback. SQLite 는 끊긴 직후 다른 요청과 겹치면 기록이 실패할 수 있음(잠금은 풀림). PostgreSQL 에서는 해당 없음 |
| 포털을 `:8000` 이 아닌 포트로 띄우면 데이터 플랫폼 (MOCK) 화면이 비어 있음 | MOCK 데이터 플랫폼의 CORS 가 `:8000` 출처만 허용 | MOCK 데이터 플랫폼을 `MOCK_DP_CORS_ORIGINS=http://127.0.0.1:<포트>` 로 실행 |
| Playwright 에서 `menuitem` 이름이 '에이전트'인 메뉴가 3개로 잡힘 | 메뉴에 '에이전트 채팅'·'멀티 에이전트'가 생겼고, 접근성 이름 앞에 아이콘 이름이 붙음(`comment 에이전트 채팅`) | 이름 전체를 정규식으로 맞춤 (`tests/web_e2e.py` → `menu`) |
| Playwright 에서 서랍 안의 요소를 못 찾음 | antd 6 의 Drawer 본문 클래스는 `.ant-drawer-section` (`.ant-drawer-content` 아님) | `.ant-drawer-section` 사용 |
| 기본 테이블을 `tables.json` 에 추가했는데 이미 쓰던 저장소에는 안 생김 | 기본 테이블을 '저장소가 비었을 때 한 번'만 만들었음 | 이름별로 만든 기록을 남기게 변경(`TableStore.seed`, kv `seeded` = 이름 목록). 화면에서 지운 기본 테이블은 되살리지 않음 |
| 데이터 화면에서 연도가 `2,026` 으로 보임 | 숫자 컬럼을 모두 `toLocaleString()` 으로 표시 | 만 이상만 쉼표(`DataPlatform.tsx` → `showNumber`) |
| 에이전트가 본인 2년치 연봉 2행을 '2명 평균'으로 답함 | 본인 행만 보이는 테이블에서 행 수를 사람 수로 셈 | 프롬프트에 '기간을 말하지 않으면 가장 최근 연도', '`count(DISTINCT 사번)`', '본인 행만 보이면 통계를 내지 않는다' 추가 (`HR_PROMPT`) |
| OpenAI SDK가 예상보다 높은 3.x로 설치됨 | `openai>=1.50`으로 지정해 최신 버전이 설치됨 | `chat.completions` 인터페이스가 그대로 있는 것을 확인함. 재현성이 필요하면 `pip freeze > requirements.lock` 고려 |

---

## 7. 다음 작업 백로그 (2026-11-01 재정리, 2026-11-28 시나리오 항목 추가)

ID는 그룹 문자 + 번호이며 순서를 바꿔도 ID는 유지합니다. 그룹 안에서는 위에 있을수록 먼저 합니다.

### A. 바로 착수 가능 (결정 불필요, 위에서부터)

| ID | 작업 | 이유 · 메모 |
|---|---|---|
| A22 | **시나리오 ID별 사양 초안** (SRS 를 `reference_usescenario.md` 의 U·D·O·SC·S 번호 기준으로 다시 뽑기) | 지금 SRS 는 시나리오 문서보다 먼저 쓰여 ID 가 연결되지 않음. 차이 목록은 [SCENARIO_GAP.md](SCENARIO_GAP.md). B7·B8 결정이 먼저 |
| A21 | **감사 로그에 도구 인자(실행한 SQL 포함)와 대상 데이터 기록**, 조회는 관리자·보안 담당자만 | 2026-11-26 결정(시나리오 O6·SC4). 지금은 인자 이름만 남김(`connectors.py`). 모델이 만든 SQL 에 개인정보가 들어갈 수 있어 보안 G/W(S1) 보강·보안 담당자 역할과 함께. MOCK 데이터 플랫폼의 판단 기록에는 이미 SQL 이 남음 |
| A23 | E2E 전체 다시 실행 (`web_e2e.py`, `e2e_data_platform.py`, `e2e_connectors.py` 등) | 범용 테이블·인사 데이터 추가 뒤 단위 테스트와 고친 구간만 확인함. 커넥터·데모 에이전트 수가 6·5 → 7·7 로 바뀌어 기대값 확인 필요 |
| A12 | 피드백·추적 활용: 👎 답변 모아 보기에서 에이전트 수정으로 바로 가기, 추적 보관 기간 | A2 후속. 추적에 도구 결과 일부가 남으므로 보관 기간은 B3(대화 보관)과 함께 결정 |
| A14 | MCP 연결: 오래 안 쓴 클라이언트 정리, 마지막 사용 시각 표시 | 연결 목록·개별 끊기(본인·관리자)는 v0.10 포털에서 완료 |
| A16 | 포털에 남은 화면: MOCK 데이터 플랫폼 시험 콘솔(사용자별 호출·IAM 편집·판단 기록), 에이전트 폼의 모델·temperature·reasoning_effort, 데이터 플랫폼 문서 안내 | 채팅·멀티 에이전트·스케줄·웹훅·커넥터·대시보드·관리자는 2026-11-29 에 완료. 예전 Streamlit 코드는 git 이력(커밋 `169337c` 의 `frontend/`)에 있음 |
| A17 | 중단 처리 마무리: 멀티 에이전트는 중단된 요청을 대화 이력에 저장, 끝나지 않은 모델 호출의 토큰 집계 | 끝난 모델 호출의 토큰 집계는 2026-11-29 에 완료(`runtime.py`·`multi_agent.py`). 지금은 중단한 멀티 에이전트 요청이 작업 화면에 남지 않고, 스트리밍 중이던 모델 호출 1회분 토큰은 빠짐 |
| A18 | 에이전트 실행을 Responses API 로 전환 | 에이전트 내부의 추론 요약을 실행 기록에 남길 수 있음. 지금 모델은 Chat Completions 에서 도구 + 추론을 함께 못 씀 |
| A19 | 포털 타입 자동 생성(Hey API)·코드 검사(Biome) 도입 | 지금은 응답 타입을 `web/src/lib/api.ts` 에 손으로 적음 |
| A20 | MCP 에서 요청한 쓰기 작업을 포털에서 승인 후 이어가기 | 지금 MCP·플레이그라운드에서는 승인 필요 도구를 실행하지 않음 (승인은 포털의 에이전트 채팅 화면에서만 가능) |
| A15 | 실제 Claude 커넥터 연결 시험 (HTTPS 공개 서버 또는 MCP tunnels) | 운영 서버 결정 필요 (D1) |
| A13 | 멀티 에이전트 위임 중 승인 (지금은 위임에서 승인 필요 도구 제외) | 오케스트레이터 일시 정지·재개가 필요해 복잡. 실사용에서 필요해지면 |
| A9 | 웹훅 보강: 발신 IP 허용 목록, HMAC 본문 서명(`X-Signature`) | GOVERNANCE L21. 쓰기 도구 차단 설정은 완료(v0.8) |
| A7 | 긴 대화 요약 | 지금은 전체 이력을 매번 전송. 스트리밍은 완료(v0.8) |

### B. 결정이 필요해 대기 중 (결정 사항은 §8)

| ID | 작업 | 필요한 결정 |
|---|---|---|
| B7 | 플랫폼의 사용자×도구 권한(역할·부서·개인별)을 없애고 시나리오대로 두 겹(에이전트 허용 범위 × 데이터 플랫폼의 사용자 권한)으로 | 유지할지 줄일지. 줄이면 사용자별 권한을 스스로 못 거르는 업무 시스템 도구에만 예외로 남길지 ([SCENARIO_GAP.md](SCENARIO_GAP.md) §6) |
| B8 | 웹훅, 에이전트를 지정하지 않은 스케줄·웹훅의 자동 라우팅 | 시나리오에 없는 기능. 시나리오에 추가할지 구현에서 뺄지 (플레이그라운드의 자동 라우팅은 남기기로 결정) |
| B9 | 보안 담당자의 권한 범위 확정, 시나리오 SC3(고위험 항목 '관리자 + 보안 담당' 추가 승인) 구현 | 지금은 전체 조회·사용(쓰기 도구·데이터 전체 열람 포함), 변경·승인 없음. 조회만으로 줄일지, 추가 승인을 맡길지 (GOVERNANCE §10, L32) |
| B1 | **실제 사내 시스템 1호 커넥터 연동** | 대상 시스템, 연동 기준(GOVERNANCE D-8) |
| B2 | SSO + 조직도 연동 (`security.get_current_user` 교체, MCP 로그인 화면도 IdP 로) | OIDC / SAML |
| B3 | 대화 보관 기간 자동 삭제 | 보관 기간 |
| B4 | 실제 데이터 플랫폼 연동 (MOCK 커넥터 → 실제 주소, 문서 검색 API 형태 맞추기) | 플랫폼 일정·API 명세 |
| B5 | 모델 게이트웨이 (대외비 → 사내 모델 경로, 대체 모델, 원화 비용) | 대외비의 외부 LLM 전송 허용 여부, Azure OpenAI·프록시 경유 여부 |
| B6 | 실제 데이터 플랫폼 신원 연동 (HMAC → JWKS 또는 OAuth 토큰 교환) | 데이터 플랫폼 팀과 방식 합의 (GOVERNANCE D-9) |

### C. 전사 확대 전에 필요

| ID | 작업 | 메모 |
|---|---|---|
| C1 | 에이전트 버전 관리 (초안 → 검토 → 게시, 프롬프트 diff, 되돌리기), 전체 공개 심사 | GOVERNANCE D-1·D-2 |
| C2 | 라우팅 평가셋과 정확도 측정, 에이전트별 대표 질문 자동 평가 | GOVERNANCE D-6, L13 |
| C3 | 결과 전달 채널(메일·메신저), 스케줄에서 허용할 도구 제한 | GOVERNANCE D-7, L14 |
| C4 | 고정 순서 워크플로 정의 (정해진 업무 절차를 단계별로 실행) | 멀티 에이전트(동적 위임)는 완료 |
| C5 | 부서 예산(부서 단위 토큰 한도) | 사용자·에이전트·부서별 집계는 완료 |
| C6 | 긴급 차단 범위 확대 (에이전트·사용자·전체) | 도구·커넥터 단위는 완료 |
| C7 | 개인정보 탐지 고도화 (이름·주소·계좌) | GOVERNANCE L5 |
| C8 | 커넥터 인증 방식 확장 (OAuth2 client credentials, 사용자 토큰 위임) | GOVERNANCE L19 |

### D. 운영 기반 (배포 전)

| ID | 작업 | 메모 |
|---|---|---|
| D0 | **전사 배포 P0** (법무·계약·보안 검토 포함) | [GOVERNANCE.md §7](GOVERNANCE.md) — 개발 외 항목이 대부분 |
| D1 | HTTPS + 네트워크 제한 (리버스 프록시, 백엔드 127.0.0.1) | GOVERNANCE L2·L3. 지금 개발 PC가 0.0.0.0으로 공인 IP에 노출됨 |
| D2 | Docker 배포 (+ 필요해지면 Alembic 마이그레이션) | PostgreSQL 전환·DB 자동 생성은 완료 (Session 3 #7). Alembic 은 컬럼 이름·타입 변경이 필요해질 때 |
| D3 | 의존성 버전 고정 (`requirements.lock`), 테스트 자동 실행(CI) | |
| D4 | 비동기 작업 큐 (긴 작업, 스케줄 실행기·웹훅 백그라운드 이전, 재시도) | 지금은 요청이 끝날 때까지 대기, 웹훅은 프로세스 안 백그라운드 (L23) |
| D5 | Responses API 전환 | gpt-6-luna에서 추론과 도구를 함께 쓰려면 필요 |
| D6 | 프론트 기술 전환 | **진행 중 (2026-11-25 결정)**: React 포털 1차 완료(로그인·에이전트·MCP 공개·플레이그라운드·연결·MOCK 데이터). 나머지 화면 이전은 A16 |

### 완료

| 작업 | 시점 |
|---|---|
| 인증·권한, SSRF 차단, 토큰 사용량 저장 | Session 1 #6 |
| 도구 역할·부서 권한, 관리자 토큰 한도 설정 | Session 1 #7 |
| 자동 라우팅, 스케줄, 개인별 권한, 대시보드, 에이전트·부서별 사용량 | Session 2 #1 |
| 메뉴명 "에이전트 채팅" | Session 3 #2 |
| 커넥터 (MCP·REST API 연결 틀, MOCK 시스템 2종) | Session 3 #3 |
| 데이터 권한 분리(서명 신원 토큰) + MOCK 데이터 플랫폼 4개 서비스, 웹훅(구 A5), 멀티 에이전트(구 C4 동적 협업) | Session 3 #5 |
| 문서는 데이터 플랫폼에서만: 포털 업로드·조각 검색·에이전트 문서 범위, 내장 표준 문서 이전 (구 A1·A10) | Session 3 #6 |
| PostgreSQL 전환 + 시작 시 DB 자동 생성(`DB_AUTO_CREATE`) (구 D2 일부) | Session 3 #7 |
| 업무 데이터 도구 제거(구 A11), 실행 추적·피드백(구 A2), 실행 전 사람 승인(구 A4), 커넥터 등록 승인·허용 주소·도구 설명 검토(구 A6), 스트리밍(구 A7 일부), 동시 위임(구 A8), 웹훅 쓰기 도구 차단 설정(구 A9 일부). 구 A3(도구 결과 마스킹)은 데이터 플랫폼 책임으로 제외 | Session 3 #8 |
| 한 번에 띄우기(`run_all.cmd`·`restart.cmd`), 플레이그라운드 예시 질문 | Session 4 #1 |
| 시나리오 문서 대비 구현 차이 분석 | Session 4 #2 |
| MOCK 데이터 플랫폼 범용 테이블(CSV·권한·읽기 전용 SQL) + 포털 화면 + [데모] 데이터 조회 (SQL) | Session 4 #4 |
| 인사 분석용 테이블 6개 + [데모] 인사정보 분석 + 예시 질문 | Session 4 #5 |
| README 간소화, 상세를 `docs/` 로 이전 | Session 4 #6 |

## 8. 미결 사항

- 첫 연동 대상 사내 시스템과 업무, 데이터 플랫폼 일정
- SSO 방식 (OIDC / SAML)
- **대외비 데이터를 외부 LLM(OpenAI)으로 보내도 되는지** — GOVERNANCE §10-2
- 대화 보관 기간
- 사내망에서 OpenAI API로 직접 접속할 수 있는지, 아니면 Azure OpenAI·프록시를 거쳐야 하는지
- 운영 서버 위치와 접근 허용 범위
- **시나리오 정합** ([SCENARIO_GAP.md](SCENARIO_GAP.md) §5): 플랫폼의 사용자×도구 권한을 두 겹으로 줄일지, 웹훅을 시나리오에 넣을지 뺄지, 채팅·스케줄·웹훅의 자동 라우팅을 어떻게 할지

---

## 9. AI에게 작업을 맡길 때 쓰는 프롬프트 템플릿

```
docs/DEVELOPMENT_LOG.md, README.md, docs/SDS.md 를 먼저 읽어. (사양 기준: docs/reference_usescenario.md, 차이: docs/SCENARIO_GAP.md)
작업: <무엇을>
조건: DEVELOPMENT_LOG §4 규칙을 지키고, 끝나면 §5 검증 루틴을 실행해서 결과를 보여줘.
마지막에 DEVELOPMENT_LOG §1 타임라인과 §7 백로그, 그리고 바뀐 내용이 있으면 SRS/SDS 를 갱신해.
```

예시:

```
위 템플릿대로. 작업: 백로그 3번 — 대화를 RETENTION_DAYS(환경변수, 기본 365) 지나면 자동 삭제하는
배치를 백엔드 시작 시와 매일 자정에 돌리고, 삭제 건수를 감사 로그(system.retention)에 남겨.
tests/unit_governance.py 에 테스트를 추가하고 GOVERNANCE.md L4 상태를 갱신해.
```
