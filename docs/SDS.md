# 소프트웨어 설계 명세서 (SDS) — Agent Platform

| 항목 | 내용 |
|---|---|
| 문서 버전 | 0.14 |
| 작성일 | 2026-11-01 (최근 수정 2026-11-29) |
| 대상 시스템 버전 | v0.10.0 |
| 관련 문서 | [SRS.md](SRS.md), [GOVERNANCE.md](GOVERNANCE.md), [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md), 사용법 [USER_GUIDE.md](USER_GUIDE.md), MOCK 데이터 [DATA_PLATFORM_MOCK.md](DATA_PLATFORM_MOCK.md), 실행·환경변수 [RUNNING.md](RUNNING.md) |

| 버전 | 변경 |
|---|---|
| 0.1 | MVP: 에이전트 CRUD, 대화, 도구 루프 |
| 0.2 | 인증·권한·감사(거버넌스 1단계), 표준 문서(llms.txt MOCK, v0.7에서 데이터 플랫폼으로 이전), 에이전트 목록 검색·필터, 라우터 분리, `reasoning_effort`, 기본 모델 `gpt-6-luna` |
| 0.3 | `AUTH_MODE=mock`(테스트 사용자 선택), 도구 사용 권한(역할·부서·사용 중지)을 DB 정책으로 전환, 토큰 한도를 DB 설정(전체·개별)으로 전환, MOCK 부서·관리자 도구 3종, 데모 에이전트 |
| 0.4 | 자동 라우팅(`orchestrator.py`, `POST /route`), 스케줄(`scheduler.py`, `/schedules`), 개인별 도구 권한(`user_tool_overrides`), 에이전트 개인 공유(`agents.shared_users`), 관리자 대시보드(`GET /dashboard`), 프론트 `views/` 분리 |
| 0.5 | 커넥터(`connectors.py`, `/connectors`, `connectors` 테이블): MCP·OpenAPI 기능 발견 → 동적 도구 등록, MOCK 사내 시스템 2종(`mock_systems/`), 메뉴명 "에이전트 채팅" |
| 0.6 | 멀티 에이전트(`multi_agent.py`, `/orchestrate`, `orchestrations`·`orchestration_steps`), 웹훅(`webhooks.py`, `/hooks/{id}`, `/webhooks`, `webhooks`·`webhook_events`), 요청자 신원 서명 토큰(`identity.py`, `connectors.identity_secret_env`), MOCK 데이터 플랫폼(`mock_systems/data_platform.py`), 스케줄·웹훅 실행 경로를 `multi_agent.execute`로 통일, 커넥터 삭제 시 권한 행 삭제, 테스트 사용자 `user_c` |
| 0.7 | **문서도 데이터 플랫폼에서만**: 내장 표준 문서(`knowledge.py`, `routers/knowledge.py`, `tools/knowledge_tools.py`, `backend/knowledge/`) 삭제 → MOCK 데이터 플랫폼 문서 저장소(`mock_systems/dp_docstore.py`: 컬렉션·업로드·본문 추출·조각 검색)와 문서 포털(`/portal`)로 이전. 에이전트 문서 범위(`agents.doc_collections`, 실행 시 `collections` 인자 고정), `GET /doc-collections`, 플랫폼 열람 등급(`policy.can_read_classification`) 제거 |
| 0.8 | 실행 엔진을 이벤트 생성기(`runtime.agent_events`, `multi_agent.orchestrate_events`)로 재구성 → **스트리밍**(`streaming.py`, SSE), **실행 추적**(`run_traces`, `routers/runs.py`)·피드백, **실행 전 사람 승인**(`tool_approvals`, `tool_policies.requires_approval`, `Tool.writes`), **동시 위임**(`ORCH_MAX_PARALLEL`), 웹훅 `block_write_tools`, **커넥터 등록 승인·허용 주소·도구 설명 검토**(`connectors.approval_status`·`tool_reviews`). 내장 업무 데이터 도구 2종 삭제. PostgreSQL 검증 + `DB_AUTO_CREATE` |
| 0.10 | 포털(React) 9-1절: 세션 로그인, MCP 공개 승인, 플레이그라운드, 연결 관리, MOCK 데이터 관리, /app 서빙 |
| 0.11 | MOCK 데이터 플랫폼 **범용 테이블**(`mock_systems/dp_tables.py`, `/tables/*`, `/console/tables*`, 커넥터 `dp_tables`): CSV 올리기, 테이블·컬럼·행 권한, 읽기 전용 SQL. 인사 분석용 기본 테이블 6개와 데모 에이전트 2개. 8절 '범용 테이블'. 플랫폼(백엔드) 코드는 변경 없음 (대상 시스템 버전 그대로) |
| 0.12 | **보안 담당자 역할** `security`: `policy.SEE_ALL_ROLES`·`can_see_all`(관리자·보안 담당자는 남의 에이전트·커넥터·실행 추적·스케줄·웹훅·MCP 연결과 관리 API 의 GET 을 조회), `is_security`(도구의 역할·부서 규칙 미적용, 플레이그라운드에서 승인 전 에이전트 시험). 변경 API 는 그대로 `admin` 만. MOCK 데이터 플랫폼은 IAM 역할 `security_officer`(`dp_tables.FULL_ACCESS_ROLE`)에 다섯 서비스 전체 열람. API 표의 권한 칸이 `admin` 인 조회(GET)는 `security` 도 가능 |
| 0.13 | **Streamlit 화면 제거** (2026-11-29): `frontend/`, `run_frontend.ps1`, `tests/ui_smoke.py`, `requirements.txt` 의 streamlit 삭제. 화면은 포털(9절) 하나. 채팅·멀티 에이전트·스케줄·웹훅·커넥터·대시보드·관리 기능은 백엔드 API 그대로이고 화면만 없음 |
| 0.14 | **포털 운영 화면** (2026-11-29, 9-1절): 에이전트 채팅(`Chat.tsx`), 멀티 에이전트, 스케줄, 웹훅, 커넥터, 대시보드, 관리자. 백엔드 API 는 그대로 쓰고 화면만 추가. 실행 엔진: 스트리밍이 중간에 끊겨도 그때까지 쓴 토큰을 감사 기록(= 일일 한도)에 남기고(`runtime.py`·`multi_agent.py` 의 GeneratorExit 처리), 정리 중 오류가 나도 DB 세션을 닫음(`streaming.py`) |

---

## 1. 요약

1. **구조**: 브라우저(포털, React 빌드본) → FastAPI 백엔드(:8000, 포털을 `/app/` 에서 함께 제공) → OpenAI Chat Completions API. 포털과 외부 시스템은 REST 로, AI 클라이언트는 MCP(`/mcp`)로 백엔드를 호출합니다.
2. **식별·권한**: 사용자는 `X-User`(mock 모드, 테스트용)나 `X-API-Key`(외부 연동)로 식별합니다. 접근 판단은 모두 `policy.py`에서 합니다. 대상은 역할, 에이전트 공개 범위, **도구 사용 권한(역할·부서·사용 중지)** 입니다. 데이터·문서 열람 권한은 판단하지 않습니다(데이터 플랫폼 몫).
3. **실행**: `runtime.run_agent()`는 다음 순서로 처리합니다.
   - 토큰 한도 확인 (DB 설정)
   - 개인정보 마스킹
   - **요청자가 쓸 수 없는 도구 제외**
   - GPT ↔ 도구 반복 (최대 8회)
   - 감사 기록
4. **정책은 데이터**: 도구 권한(`tool_policies`, 개인별 `user_tool_overrides`)과 토큰 한도(`settings`, `users.daily_token_limit`)는 DB에 두고 관리자 화면·API로 바꿉니다.
5. **멀티 에이전트(기본 실행 방식)**: `multi_agent.orchestrate()`의 오케스트레이터 모델이 `call_agent(agent_id, task)` 함수 호출로 요청자 권한 기준 후보 에이전트들에게 작업을 맡기고, 각 위임을 같은 `run_agent()`로 실행한 뒤 결과를 종합합니다. API 요청·스케줄·웹훅이 모두 `multi_agent.execute()`를 거칩니다(에이전트를 지정하면 그 에이전트 1개). 단일 에이전트 라우팅(`orchestrator.route_and_run`, `POST /route`)도 유지합니다.
5-1. **웹훅**: `POST /hooks/{id}`가 토큰(해시 비교)·사용 여부·크기·분당 건수를 검사하고 이벤트를 기록한 뒤, 백그라운드(또는 `wait=true`면 동기)로 소유자 권한 실행합니다.
6. **문서**: 플랫폼은 문서를 저장하지 않습니다. 에이전트는 데이터 플랫폼 문서 커넥터(`dp_docs`)의 `search_documents`(본문 조각 검색)·`read_document`로 읽고, 에이전트의 `doc_collections`가 검색 범위를 고정합니다. 문서 올리기는 데이터 플랫폼 포털에서 합니다.
7. **커넥터**: 관리자가 MCP 서버·REST API를 등록하면 `connectors.sync`가 기능 목록을 읽어 `REGISTRY`에 `<커넥터>__<기능>` 도구로 **실행 중에** 등록합니다. 호출은 커넥터 설정 사본을 쥔 클로저가 대행하고(비밀값은 환경변수), 권한·감사는 내장 도구와 같은 경로를 탑니다.
7-1. **데이터 권한 분리**: 플랫폼은 데이터 접근 권한을 판단하지 않습니다. `identity_secret_env`가 있는 커넥터는 요청자 신원을 서명 토큰(`X-Platform-Identity`)으로 보내고, 데이터 플랫폼이 허용·필터·마스킹·거부를 정합니다. 401·403은 감사에 `denied`로 남깁니다.
8. **데이터**: 테이블 20개(generated_files·oauth_clients·oauth_grants 포함, users, agents, conversations, messages, audit_logs, tool_policies, user_tool_overrides, settings, schedules, schedule_runs, connectors, orchestrations, orchestration_steps, webhooks, webhook_events, **run_traces, tool_approvals**). SQLite 기본, PostgreSQL 검증. 메시지는 OpenAI 형식 그대로 저장하고, 감사 로그에는 본문 없이 메타데이터만 저장합니다.

---

## 2. 아키텍처

```
 브라우저 ──HTTP──▶ 포털 (web/dist, 백엔드가 /app/ 에서 제공)      AI 클라이언트 ──MCP──▶ /mcp
                    세션 쿠키 (HttpOnly) · 외부 연동은 X-API-Key
                         │ REST (JSON)
                         ▼
 ┌──────────────── FastAPI (backend/app/) :8000 ───────────────────────────┐
 │ main.py ─ 미들웨어(접속 IP → context) ─ 라우터                           │
 │   routers/ users · agents · conversations · orchestrations · routing ·  │
 │            schedules · webhooks(/hooks) · connectors · governance       │
 │   multi_agent.py ── 오케스트레이터 ── call_agent ──▶ runtime.run_agent (위임마다) │
 │        │ Depends                                                        │
 │   security.py (API 키 → User, 역할 검사)   policy.py (모든 접근 판단)     │
 │        │                                                                │
 │   runtime.py ── 토큰 한도 ─ guardrails(마스킹) ─ GPT 루프 ─ audit         │
 │        │  ToolContext(요청 사용자) contextvar                    ┌──────────────┐
 │        ├──▶ tools/ builtin (시각·계산·fetch_url[SSRF 차단]) ────┼─▶ 공개 웹    │
 │        ├──▶ 커넥터 도구 ── X-Platform-Identity(서명) ──▶ 데이터 플랫폼·사내 시스템 (권한 판단은 그쪽)
 │        └──▶ OpenAI chat.completions ────────────────────────────┼─▶ OpenAI API │
 │   db.py (SQLAlchemy) ──▶ SQLite agent_platform.db               └──────────────┘
 └─────────────────────────────────────────────────────────────────────────┘
```

## 3. 기술 스택 (2026-10-24 설치 기준)

| 영역 | 구성 | 버전 |
|---|---|---|
| 언어 | Python | 3.12.10 |
| 백엔드 | FastAPI / Starlette / Uvicorn | 0.162.0 / 1.9.0 / 0.54.0 |
| ORM · 검증 | SQLAlchemy / Pydantic | 2.1.6 / 2.14.1 |
| LLM | openai SDK | 3.37.0 |
| HTTP | httpx(도구), requests(테스트·데모 스크립트) | 0.28.1 / 2.34.2 |
| 프론트 | React + Vite + Ant Design (포털, 9절) | 9절 참고 |
| DB | SQLite (기본), `DATABASE_URL`로 교체 가능 | — |

> `requirements.txt`는 하한 버전만 지정합니다(`>=`). 버전을 고정하지 않았습니다.

---

## 4. 모듈 설계

| 파일 | 책임 |
|---|---|
| `config.py` | 환경변수와 기본값 (§10) |
| `db.py` | ORM 모델 5종, 엔진·세션, `init_db()`(테이블 생성 + 없는 nullable 컬럼 자동 추가) |
| `context.py` | 요청 단위 contextvar: `client_ip`(감사 로그용), `tool_context`(도구가 요청 사용자·세션을 참조) |
| `security.py` | `get_current_user`(X-API-Key → 해시 조회 / mock 모드 X-User → 아이디 조회, 401), `require_roles`(403), `bootstrap`(최초 관리자, 테스트 사용자 4명, 데모 에이전트 3개, 도구 정책·토큰 한도 초기값) |
| `policy.py` | 권한 판단 함수: `can_create_agent`, `can_view_agent`, `can_edit_agent`, `tool_denial_reason`·`can_use_tool`(요청자 실행 권한), `can_attach_tool`, `can_read_classification`, `can_access_conversation` |
| `governance_store.py` | `load_tool_policies`(DB 값, 없으면 코드 기본값), `save_tool_policy`, `get/set_setting`, `effective_token_limit`(개별 > 전체 기본값), `tokens_used_today` |
| `guardrails.py` | `mask_pii()`: 주민등록번호·카드번호·휴대폰번호 정규식 마스킹 |
| `audit.py` | `record()`: 감사 로그 1건 기록 (기본 즉시 commit, 루프 안에서는 `commit=False`) |
| `runtime.py` | `agent_events()`(실행 이벤트 생성기: start·delta·tool_start·tool_end·approval_required·done, 실행 추적 기록), `run_agent()`(이벤트를 끝까지 소비해 최종 결과), `model_turn()`(모델 호출 1회, 스트리밍이면 글자 조각·도구 호출 조각 조립), `toolset()`(요청자 기준 사용 가능·제외·승인 대상 도구, approval 모드 ask·block·allow), `execute_tool()`(도구 1건, 이 동안만 `tool_context` 설정), `decide_approval()`(승인→실행·거부, tool 메시지 추가), `ensure_token_budget()` |
| `files.py` | 답변으로 만든 파일: `validate`(모델이 넘긴 내용 정리·검증), `render_docx`(python-docx, 맑은 고딕, 표·글머리표, 초안 안내), `render_xlsx`(openpyxl, 시트 이름 정리, 머리글 굵게·고정·필터), `safe_filename` |
| `tools/file_tools.py` | `create_word_document`, `create_excel_file` (자동 도구 `runtime.AUTO_TOOLS` — 에이전트에 붙이지 않아도 사용, 위임받은 에이전트 제외). 내용을 `generated_files`에 저장하고 `{file_id, filename}` 반환, 감사 `file.create` |
| `mcp_server.py` | 에이전트를 MCP 서버로: 도구 `list_agents`·`ask_agent`·`ask_multi_agent`(연결한 사용자 권한, approval=block), `_run`(사용자 확인·분당 호출 수·사용자별/전체 동시 실행 제한·스레드 실행·감사 `mcp.call`), `build_http_app`(Streamable HTTP, stateless, Host·Origin 검사), `main`(stdio, `AGENT_PLATFORM_API_KEY`, 호출마다 키 재확인). 실행 파일 `backend/mcp_stdio.py` |
| `mcp_oauth.py` | MCP 용 OAuth 2.1 인가 서버(SDK `OAuthAuthorizationServerProvider` 구현): 동적 등록(돌아갈 주소 허용 목록), 인가 → 로그인·동의 화면(`/mcp-auth/login`, mock+로컬+루프백만 사용자 선택, 그 외 API 키), 코드·refresh 1회 교환(행 잠금+삭제 건수, 재사용 시 묶음 폐기·10초 유예), 토큰에 키 지문(재발급 시 무효), 최대 90일, 플랫폼 API 키 Bearer 수용. DB 작업은 스레드 |
| `streaming.py` | `stream_events(make_events)`: 이벤트 생성기를 SSE(`data: {JSON}`)로. 응답 동안 쓸 DB 세션을 따로 열고, 첫 이벤트까지 미리 실행해 시작 전 오류는 HTTP 오류로, 이후 오류는 `error` 이벤트로 |
| `multi_agent.py` | `orchestrate_events`(오케스트레이터 루프 이벤트: start·step_start·step_done·delta·done, 최대 `ORCH_MAX_ROUNDS`회 판단·`ORCH_MAX_DELEGATIONS`회 위임, 추적·감사 `orchestrate`), `orchestrate`(소비), `_prepare`(call_agent 검증 → step + 위임 대화), `_run_delegation`(위임 1건을 **자기 DB 세션**으로 `run_agent`, 승인 필요 도구 제외), 한 번에 맡긴 작업은 `ThreadPoolExecutor`로 동시 실행(`ORCH_MAX_PARALLEL`, SQLite 는 1), `execute`(스케줄·웹훅 공통, approval 기본 block) |
| `webhooks.py` | `new_token`·`hash_token`, `parse_payload`(JSON 아니면 `{"text"}`), `payload_keys`, `build_prompt`(`{payload}` → `<event_data>` 블록 + 주의문), `run_event`(소유자 권한 실행, 결과 기록, 감사 `webhook.run`), `run_event_background` |
| `identity.py` | `sign`(JWT HS256: iss·iat·exp(120초)·sub·name·dept·role·aud(커넥터)·agent_id·conversation_id), `verify`(테스트·하위 시스템 예시) |
| `orchestrator.py` | `router_candidates`(요청자가 볼 수 있는 에이전트 + 쓸 수 있는/제외되는 도구, 많으면 키워드 선별. 멀티 에이전트도 사용), `describe_candidate`, `choose_agent`(라우터 모델 1회 호출, 감사 `route`), `route_and_run`(선택 → 새 대화 → `run_agent`) |
| `scheduler.py` | `compute_next_run`, `run_schedule`(소유자 권한 실행, 결과 기록), `tick`(조건부 UPDATE로 선점 후 실행), `SchedulerThread` |
| `connectors.py` | `discover_mcp`·`call_mcp`(mcp 2.x `Client` + `streamable_http_client`, 호출마다 연결), `parse_openapi`(`$ref` 펼침, path·query 파라미터·JSON 본문 → 입력 스키마, GET 외는 `allow_write`일 때만)·`call_openapi`(httpx), `build_headers`(환경변수 비밀값 + 요청자 헤더 + 서명 신원 토큰), `register`/`unregister`(REGISTRY 동적 등록, `Tool.source`=커넥터 이름), `sync`(실패해도 상태만 기록), `purge_policies`(삭제 시 권한 행 삭제), `load_all`(시작 시 캐시로 등록 + 삭제된 커넥터의 남은 권한 행 정리 + 없어진 내장 도구를 에이전트에서 제거), `allowed_hosts`·`host_allowed`·`check_hosts`(허용 주소), `is_approved`·`tool_hash`·`review_status`·`mark_reviews`(등록 승인·도구 설명 검토 — 미승인 커넥터·검토 전 도구는 `register`에서 제외) |
| `routers/*.py` | REST 엔드포인트 (§6) |
| `tools/registry.py` | `Tool`(name, description, parameters, func, risk, **roles, departments** = 기본 사용 권한, `writes` = 데이터를 바꾸는 도구 → 기본 실행 전 승인), `REGISTRY`, `@tool` |
| `tools/builtin.py` | `get_current_time`, `calculator`, `fetch_url` + `check_public_url`(SSRF) |
| `tools/mock_tools.py` | `get_platform_status`(관리자, 플랫폼 자체 현황). 업무 데이터 도구는 두지 않음 (데이터 플랫폼 커넥터로) |
| `manage.py` | CLI: `list-users`, `create-user`, `rotate-key` |
| `mock_systems/` | 시연용 MOCK 사내 시스템: `itsm_mcp_server.py`(MCPServer, :9201/mcp), `access_control_api.py`(FastAPI, :9202, X-API-Token), `data_platform.py`(FastAPI, :9203, 서비스 5개(인사·영업·문서·고객·범용 테이블)를 하위 앱으로 mount, 서명 토큰 검증 + `data_platform_iam.json` 기준 판단, 결정 로그 `/audit/decisions`, **시험 콘솔 `/console/*`**: 조회 API 목록·고른 사용자 신원으로 호출(데이터 플랫폼이 직접 서명, 발급자 dp-console)·IAM 편집/초기화(`data_platform_store/iam.json`)·원본 데이터), `dp_tables.py`(범용 테이블: 저장·CSV·권한 적용·읽기 전용 SQL), `dp_docstore.py`(문서 저장·조각 검색), `run_mock_systems.py`(셋 다 실행), `setup_demo.py`(커넥터 7개·데모 에이전트 7개 등록), `send_event.py`(웹훅 이벤트 발송) |

---

## 5. 데이터 모델

```
users 1 ──< agents (owner_id)          audit_logs (user_id·username 사본, FK 없음)
users 1 ──< conversations (user_id)
agents 1 ──< conversations 1 ──< messages
users 1 ──< orchestrations 1 ──< orchestration_steps ··· conversation_id (source=delegated)
users 1 ──< webhooks 1 ──< webhook_events ··· orchestration_id | conversation_id
```

- 에이전트를 삭제하면 소속 대화와 메시지도 삭제됩니다(ORM cascade, 다른 사용자의 대화 포함).
- 사용자는 소유한 에이전트나 대화(멀티 에이전트 작업 포함)가 있으면 삭제할 수 없고(409), 비활성화로 처리합니다. 스케줄·웹훅·개인별 권한은 함께 삭제됩니다.
- 감사 로그는 사용자를 삭제해도 남도록 FK를 걸지 않았습니다.

### users

| 컬럼 | 타입 | 설명 |
|---|---|---|
| id | INTEGER PK | |
| username | VARCHAR(50) UNIQUE | `^[A-Za-z0-9._-]{2,50}$` |
| display_name, department | VARCHAR | 부서는 `department` 공개 범위 판단에 사용 |
| role | VARCHAR(20) | `admin` / `builder` / `user` (기본 user) |
| clearance | VARCHAR(20) | `public` / `internal` / `confidential` (기본 internal) |
| api_key_hash | VARCHAR(64) UNIQUE | 외부 연동 키의 SHA-256 hex. 원문 키는 저장하지 않음 (mock 사용자는 임의값) |
| is_active | BOOLEAN | false면 즉시 차단 |
| daily_token_limit | INTEGER NULL | 개별 일일 한도. NULL = 전체 기본값, 0 = 제한 없음 |
| created_at | DATETIME | UTC |

### tool_policies · settings

| 테이블 | 컬럼 | 설명 |
|---|---|---|
| tool_policies | tool_name PK, allowed_roles JSON NULL, allowed_departments JSON NULL, enabled BOOL, updated_by, updated_at | NULL = 제한 없음. 시작 시 등록 도구마다 행이 없으면 코드 기본값으로 생성 (관리자가 바꾼 값은 유지) |
| settings | key PK, value JSON | `daily_token_limit`(전체 기본 한도), `demo_seeded_names`(이미 만든 데모 에이전트 이름) |
| user_tool_overrides | id, user_id FK, tool_name, effect(allow·deny), updated_by, updated_at — UNIQUE(user_id, tool_name) | 개인별 도구 권한. 사용자 삭제 시 함께 삭제 |

### schedules · schedule_runs

| 테이블 | 주요 컬럼 | 설명 |
|---|---|---|
| schedules | owner_id, name, prompt, agent_id(NULL = 멀티 에이전트), schedule_type(once·interval·daily), run_at, interval_minutes, daily_time("HH:MM" 현지), enabled, **next_run_at**(UTC, index), last_run_at, last_status | 사용자 삭제 시 함께 삭제 |
| schedule_runs | schedule_id, trigger(scheduler·manual), started_at, finished_at, status(success·no_agent·failed·skipped), agent_id·agent_name(멀티 에이전트면 참여 에이전트 이름 목록), route_reason, confidence, conversation_id, **orchestration_id**, reply_preview(500자), tokens, error | `conversation_id`·`orchestration_id`·`route_reason`·`reply_preview`는 API에서 소유자에게만 반환 |

### orchestrations · orchestration_steps (멀티 에이전트)

| 테이블 | 주요 컬럼 | 설명 |
|---|---|---|
| orchestrations | user_id, title, source(route·schedule·webhook), status(running·success·error), **messages** JSON(오케스트레이터 시점 OpenAI 메시지: user / assistant(call_agent) / tool(에이전트 결과) / assistant(최종)), tokens(오케스트레이터+에이전트 누적) | 본인만 조회. 오류 시 messages 는 바꾸지 않음(짝 안 맞는 호출 방지) |
| orchestration_steps | orchestration_id(CASCADE), turn, agent_id, agent_name, task, status(success·error·denied·limit), conversation_id(위임 실행 대화), reply, tools_called, blocked_tools, tokens, elapsed_ms, error | 위임 1건 = 1행 |

### webhooks · webhook_events

| 테이블 | 주요 컬럼 | 설명 |
|---|---|---|
| webhooks | owner_id, name, description, **token_hash**(SHA-256), token_hint(끝 4자), agent_id(NULL = 멀티 에이전트), prompt_template(`{payload}`), enabled, max_per_minute, last_event_at | 사용자 삭제 시 함께 삭제 |
| webhook_events | webhook_id(CASCADE), trigger(external·test), received_at(index), finished_at, status(accepted·running·success·no_agent·failed·skipped), payload_bytes, payload_keys(최상위 키, 본문 저장 안 함), client_ip, agents, orchestration_id, conversation_id, reply_preview(1000자), tokens, error | 결과 본문·대화 ID는 소유자에게만 반환. 분당 한도는 최근 60초 행 수로 계산 |

### connectors

| 컬럼 | 설명 |
|---|---|
| name (UNIQUE, `^[a-z][a-z0-9_]{1,29}$`) | 도구 이름 접두어. 도구 = `name__<기능>` (64자 제한, 허용 문자 외는 `_`) |
| display_name, description, type(mcp·openapi), url, base_url | url = MCP 엔드포인트 또는 OpenAPI 명세 주소. base_url 없으면 명세 `servers` → 명세 주소의 origin |
| auth_header, auth_prefix, **secret_env** | 비밀값은 저장하지 않고 환경변수 이름만 저장 |
| forward_user, allow_write | 요청자 헤더 전달 여부(참고용, 위조 가능), OpenAPI 쓰기 API 포함 여부 |
| **identity_secret_env** | 요청자 신원 서명 토큰의 비밀값이 든 환경변수 이름 (값은 저장 안 함). 지정하면 `X-Platform-Identity` 전송 |
| default_risk, default_roles, default_departments | 새로 찾은 도구의 기본 권한 (쓰기 도구는 risk high + roles=admin 고정) |
| enabled, status(ok·error·never), status_message, last_synced_at | 중지하면 도구 등록 해제 |
| tools_cache JSON | `{"tools": [{name, description, input_schema, read_only, method?, path?, locations?}], "base_url"}` — 재시작 시 네트워크 없이 등록 |
| created_by, created_at, updated_at | |

### 기타 컬럼 추가

| 테이블 | 컬럼 | 설명 |
|---|---|---|
| agents | shared_users JSON NULL | 개인 공유 대상 아이디 목록 |
| conversations | source VARCHAR(20) NULL | chat(NULL) · route · schedule · webhook · delegated(멀티 에이전트 위임) |

### agents

| 컬럼 | 타입 | 설명 |
|---|---|---|
| id | INTEGER PK | |
| name | VARCHAR(100) UNIQUE | 전체에서 유일 |
| description, system_prompt | TEXT | system_prompt가 빈 값이면 system 메시지를 보내지 않음 |
| model | VARCHAR(100) | 생략 시 `GPT_MODEL` |
| temperature | FLOAT NULL | NULL이면 보내지 않음 |
| reasoning_effort | VARCHAR(20) NULL | NULL이면 보내지 않음. 생략 시 `GPT_REASONING_EFFORT` |
| tools | JSON | 도구 이름 배열 |
| owner_id | INTEGER NULL FK→users | 생성자 |
| visibility | VARCHAR(20) NULL | `private` / `department` / `public`. NULL은 private로 취급 |
| created_at / updated_at | DATETIME | UTC |

### conversations · messages

| 테이블 | 주요 컬럼 |
|---|---|
| conversations | id, agent_id(FK), **user_id**(FK, 대화 소유자), title(첫 메시지 앞 40자), created_at |
| messages | id, conversation_id, role(user/assistant/tool), content, tool_calls(JSON), tool_call_id, created_at |

**불변조건**: `tool_calls`가 있는 assistant 메시지 바로 뒤에는 각 호출 ID에 대응하는 `tool` 메시지가 이어집니다. 실행 중 오류가 나면 그 회차의 미저장 메시지는 롤백합니다.

### audit_logs

| 컬럼 | 설명 |
|---|---|
| created_at (index) | UTC |
| user_id (index), username | 행위자 (인증 실패 시 NULL) |
| action (index) | `chat`, `orchestrate`, `connector.call`, `agent.create` 등. 전체 목록은 GOVERNANCE §4 |
| target_type, target_id | 예: `agent:3`, `document:SEC-001` |
| outcome | `success` / `denied` / `error` |
| tokens | chat·route·orchestrate 의 토큰 합계 (사용량·한도 계산에 사용) |
| detail (JSON) | 메타데이터 (에이전트 ID, 모델, 호출 도구, 마스킹 건수 등). **대화 본문 없음** |
| client_ip | 요청 IP |

---

## 6. API 명세

Base URL: `http://<host>:8000` · 형식: JSON · 식별: `X-User`(mock 모드) 또는 `X-API-Key` 헤더 (`/health`, `/auth/personas` 제외, `/hooks/{id}`는 `X-Webhook-Token`) · Swagger: `/docs`(Authorize)

공통 오류: **401** 식별 정보 없음·없는 사용자·무효 키·비활성, **403** 권한 없음, **404** 없음 또는 볼 권한 없음(존재 여부 숨김), **422** 입력 검증 실패

### 사용자 (`routers/users.py`)

| 메서드 | 경로 | 권한 | 설명 |
|---|---|---|---|
| GET | `/auth/personas` | 없음 (mock 모드만, 아니면 404) | 로그인 화면용 활성 사용자 목록 |
| GET | `/me` | 전체 | 내 정보 + `tokens_today`, `effective_token_limit`, `token_limit_source`(user/default) |
| GET | `/departments` | 전체 | 등록된 부서 목록 |
| GET | `/directory` | 전체 | 활성 사용자 아이디·이름·부서 (개인 공유 대상 선택용) |
| GET | `/users` | admin | 사용자 목록 (`daily_token_limit` 포함) |
| POST | `/users` | admin | 생성 → 201 `UserWithKey`(외부 연동 키 포함, 이 응답에서만 표시). 409 중복 |
| PATCH | `/users/{id}` | admin | 이름·부서·역할·등급·활성·**개별 토큰 한도**(null = 기본값으로) 변경. 자기 자신의 관리자 해제·비활성화는 400 |
| POST | `/users/{id}/rotate-key` | admin | 외부 연동 키 발급·재발급 (기존 키 즉시 무효) |
| DELETE | `/users/{id}` | admin | 소유 에이전트·대화·멀티 에이전트 작업이 없을 때만 (아니면 409). 스케줄·웹훅·개인별 권한은 함께 삭제 |

### 에이전트·도구 (`routers/agents.py`)

| 메서드 | 경로 | 권한 | 설명 |
|---|---|---|---|
| GET | `/tools` | 전체 | 도구 목록 + `risk`, `allowed_roles`, `allowed_departments`, `enabled`, `can_use`·`denial_reason`(내가 실행 가능한지·이유), `can_attach` |
| GET | `/agents?q=&tool=&mine=` | 전체 | **볼 수 있는 에이전트만**. `q`=이름·설명 검색, `tool`=도구 이름, `mine`=내 소유만 |
| POST | `/agents` | builder·admin | 생성 (소유자 = 요청자, 기본 private). 400 미등록 도구, 403 권한 밖 도구(제작자는 본인이 실행 가능한 도구만), 409 이름 중복 |
| GET | `/agents/{id}` | 볼 수 있는 사용자 | |
| PATCH | `/agents/{id}` | 소유자·admin | **새로 추가하는** 도구만 권한 검사 (기존 도구는 유지 가능) |
| DELETE | `/agents/{id}` | 소유자·admin | 204 |

### 멀티 에이전트 (`routers/orchestrations.py`) — 모두 본인 작업만 (관리자도 남의 작업 404)

| 메서드 | 경로 | 설명 |
|---|---|---|
| POST | `/orchestrate` | `{message, orchestration_id?}` → `OrchestrateResponse{orchestration_id, turn, answer, steps[OrchestrationStepOut], usage{orchestrator_tokens, agent_tokens, total_tokens}, candidates[{id,name,blocked_tools}], pii_masked}`. orchestration_id 를 주면 이어서 묻기. 404 남의 작업, 429 한도, 502 실패 |
| GET | `/orchestrations?source=&limit=` | 내 작업 목록 `{id, title, source, status, tokens, created_local, updated_local}` |
| GET | `/orchestrations/{id}` | 상세: `turns[{turn, request, answer, steps[]}]` |
| DELETE | `/orchestrations/{id}` | 204 (위임 실행 대화는 각 에이전트 대화 목록에 남음) |

`OrchestrationStepOut`: `{id, turn, agent_id, agent_name, task, status, conversation_id, reply, tools_called[], blocked_tools[], tokens, elapsed_ms, error}`

### 웹훅 (`routers/webhooks.py`)

| 메서드 | 경로 | 권한 | 설명 |
|---|---|---|---|
| POST | `/hooks/{id}?wait=` | `X-Webhook-Token` | 이벤트 수신. 401(토큰 틀림·없는 웹훅 — 구분 안 함), 403(중지·소유자 비활성), 413(`WEBHOOK_MAX_BYTES` 초과), 429(분당 한도). 기본 202 `{event_id, status: accepted}` → 백그라운드 실행 / `wait=true`면 실행 후 `WebhookEventOut` |
| GET | `/webhooks?all=` | 본인 (관리자는 all=true) | `WebhookOut` — `prompt_template`은 소유자에게만 |
| POST | `/webhooks` | builder·admin | `{name, description, agent_id?, prompt_template?, max_per_minute, enabled}` → 201 `WebhookWithToken`(토큰은 이 응답에서만) |
| GET / PATCH / DELETE | `/webhooks/{id}` | 소유자 / 관리자(enabled·삭제만, 다른 필드 403) | |
| POST | `/webhooks/{id}/rotate-token` | 소유자 | 새 토큰 (기존 즉시 무효) |
| POST | `/webhooks/{id}/test` | 소유자 | `{payload}`로 토큰 없이 실제 실행 (분당 한도 계산에 포함) |
| GET | `/webhooks/{id}/events?limit=` | 소유자·관리자 | 수신 이력 (결과 본문·작업 ID는 소유자에게만) |

### 단일 에이전트 라우팅 (`routers/routing.py`)

| 메서드 | 경로 | 설명 |
|---|---|---|
| POST | `/route` | `{message, agent_id?, dry_run?}` → `RouteResponse{routed, agent|null, confidence, reason, candidates[{id,name,blocked_tools}], route_tokens, conversation_id, chat}`. agent=null이면 실행하지 않음. 429 한도, 404 지정 에이전트 없음, 502 실행 실패 |

### 스케줄 (`routers/schedules.py`)

| 메서드 | 경로 | 권한 | 설명 |
|---|---|---|---|
| GET | `/schedules?all=` | 본인 (관리자는 all=true로 전체) | `ScheduleOut` — `prompt`는 소유자에게만, `next_run_local`·`last_run_local`은 서버 현지 시각 문자열 |
| POST | `/schedules` | 전체 | `{name, prompt, agent_id?, schedule_type, run_at?, interval_minutes?, daily_time?, enabled}`. 유형별 필수 값 없으면 422 |
| PATCH | `/schedules/{id}` | 소유자 / 관리자(enabled만, 다른 필드는 403) | 시간 관련 변경 시 next_run_at 재계산 |
| DELETE | `/schedules/{id}` | 소유자·관리자 | |
| POST | `/schedules/{id}/run` | **소유자만** | 지금 실행 → `ScheduleRunOut` |
| GET | `/schedules/{id}/runs` | 소유자·관리자 | 최근 실행 (결과 본문·사유·대화 ID는 소유자에게만) |

### 커넥터 (`routers/connectors.py`) — 관리자 (등록 요청·내 요청 조회는 제작자도)

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/connectors` | 목록 (`secret_configured`, `identity_configured`, `resolved_base_url`, 가져온 기능과 등록 여부 포함) |
| POST | `/connectors` | **등록 요청 (제작자·관리자)** → `approval_status=pending` + 기능 목록 미리 읽기(도구 등록 안 함). 허용 주소 밖이면 400. 연결 실패해도 201 + `status=error`. 409 이름 중복 |
| POST | `/connectors/{id}/approve` · `/reject` | `{note?}` 관리자, **요청자 본인은 승인 불가(403)**. 승인 시 지금 도구 설명도 승인 → 도구 등록. 대기 상태가 아니면 409 |
| POST | `/connectors/{id}/tools/review` | `{approve[], reject[]}` 관리자. 설명이 바뀌거나 새로 생긴 도구(원래 이름) 승인·반려 |
| GET / PUT | `/connectors/allowed-hosts` | `{hosts[]}` 허용 호스트 (조회: 제작자·관리자, 변경: 관리자). `*.domain` = 하위 도메인. 초기값 `CONNECTOR_ALLOWED_HOSTS` |
| GET / PATCH | `/connectors/{id}` | 조회(관리자·요청자) / 수정(관리자). 연결 정보(type·url·base_url·auth·secret_env·allow_write·identity_secret_env)가 바뀌면 재동기화 + **다시 승인 대기**, 그 외는 재등록만 (`enabled=false` → 도구 해제) |
| POST | `/connectors/{id}/sync` | 기능 목록 다시 읽기 (연결 시험) |
| POST | `/connectors/{id}/apply-defaults` | 이 커넥터 모든 도구의 정책을 커넥터 기본값으로 덮어씀 (쓰기 도구는 관리자 역할 유지) |
| DELETE | `/connectors/{id}` | 관리자(또는 승인 전 요청을 낸 제작자). 도구 등록 해제 + 그 도구의 권한 행(tool_policies·user_tool_overrides) 삭제 후 커넥터 삭제 |

`GET /tools`, `GET /tool-policies` 응답에는 `source`(builtin 또는 커넥터 이름)가 들어갑니다.

### 대화 (`routers/conversations.py`) — 모두 본인 대화만

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/conversations?agent_id=&source=&limit=` | 내 대화 목록 (최신순). `source=route`·`schedule`·`webhook`·`delegated`로 거름 |
| POST | `/conversations` | `{agent_id, title?}`. 볼 수 없는 에이전트면 404 |
| DELETE | `/conversations/{id}` | 204 |
| GET | `/conversations/{id}/messages` | 메시지 (저장순) |
| POST | `/conversations/{id}/chat` | `{message, stream?}` → `ChatResponse{reply, steps, usage, run_id, status(success·awaiting_approval), pending_approvals, …}`. `stream=true` 면 SSE. 403 에이전트 권한 상실, **409 승인 대기 중**, **429 일일 토큰 한도**, 500 `GPT_API` 없음, 502 실행 실패 |
| GET | `/conversations/{id}/approvals` | 승인을 기다리는 도구 호출 (도구·인자) |
| POST | `/conversations/{id}/approvals/{aid}` | `{decision: approve·reject, stream?}` → `{approval, remaining[], chat}`. 승인 = 권한 재확인 후 실행, 거부 = 미실행 안내. 남은 승인이 없으면 이어서 실행해 `chat`(또는 SSE). 409 이미 처리 |

### 실행 추적·피드백 (`routers/runs.py`)

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/runs/{id}` | 실행 추적 (`events`: llm·tool·approval·delegate 단계별 시간·토큰·결과). 본인 전체, **관리자는 도구 인자·결과·작업 지시를 뺀 메타데이터**, 그 외 404 |
| GET | `/runs?conversation_id=&orchestration_id=&all=` | 내 추적 목록 (관리자 all=true 면 전체 메타데이터) |
| POST | `/runs/{id}/feedback` | `{rating: 1·-1, comment?}` 본인만, 끝난 실행만(409). 다시 보내면 덮어씀 |
| GET | `/files?conversation_id=&orchestration_id=` | 내가 만든 파일 목록 |
| (MCP) | `/mcp` | Streamable HTTP MCP 서버 (Bearer: OAuth access token 또는 플랫폼 API 키). 없거나 틀리면 401 + `WWW-Authenticate: resource_metadata` |
| (MCP) | `/.well-known/oauth-protected-resource/mcp`, `/.well-known/oauth-authorization-server` | 보호 리소스·인가 서버 메타데이터 (RFC 9728·8414) |
| (MCP) | `/register`, `/authorize`, `/token`, `/revoke` | OAuth 2.1 (SDK 처리, 저장·판단은 `mcp_oauth`). `/mcp-auth/login` 은 로그인·동의 화면 |
| GET | `/files/{id}` | 파일 내려받기 (docx·xlsx, 저장된 내용으로 그때 생성). **만든 본인만**, 관리자도 404. 감사 `file.download` |
| GET | `/feedback?rating=&days=&agent_id=` | 관리자. 피드백 목록 (에이전트·의견·추적 ID·시간·토큰) |

### 문서 컬렉션 (`routers/agents.py`) — 플랫폼은 문서를 저장하지 않음

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/doc-collections` | `DOCS_CONNECTOR`(기본 `dp_docs`) 커넥터의 호출 주소로 데이터 플랫폼 `/collections`를 **요청자 서명 신원**으로 조회해 그대로 반환 `[{id, name, description, owner_department, documents(요청자가 볼 수 있는 수)}]`. 커넥터 없음·중지 503, 데이터 플랫폼 거부 401·403, 연결 실패 502 |

`AgentBase.doc_collections: list[str]` (빈 목록 = 제한 없음). v0.7에서 `/knowledge/*` API는 삭제되었습니다.

### 거버넌스 (`routers/governance.py`) — admin

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/audit-logs?user_id=&action=&outcome=&limit=` | 감사 로그 (최신순, 최대 1000) |
| GET | `/usage?days=` | 전체 사용자의 채팅 요청 수·토큰·부서·적용 한도 (최근 N일, 1 = 오늘) |
| GET | `/tool-policies` | 도구별 사용 권한 |
| PATCH | `/tool-policies/{name}` | `{allowed_roles?, allowed_departments?, enabled?}` — 빈 목록·null = 제한 없음, `enabled=false` = 전사 사용 중지. 변경 전·후를 감사 기록 |
| GET / PATCH | `/settings` | `{daily_token_limit}` 전체 기본 일일 토큰 한도 (0 = 무제한). 변경 전·후를 감사 기록 |
| GET | `/users/{id}/permissions` | 사용자 1명의 실제 권한: 도구별 `policy_scope`·`override`·`can_use`·`denial_reason`, 볼 수 있는 에이전트와 이유(`via`), 오늘 토큰·적용 한도 |
| PUT | `/users/{id}/tool-overrides/{tool}` | `{effect: allow|deny|null}` 개인별 도구 권한 (null = 해제). 감사 `tool_override.update` |
| GET | `/dashboard?days=` | `{kpis, daily[], by_department[], top_agents[], top_users[], denied_by_action[], routing[], near_limit[], recent_errors[]}` — 서버 현지 날짜 기준 |

### 주요 스키마

```jsonc
// AgentOut
{ "id": 3, "name": "규정 안내", "description": "...", "system_prompt": "...",
  "model": "gpt-6-luna", "temperature": null, "reasoning_effort": "none",
  "tools": ["read_company_standard"], "visibility": "department",
  "owner_id": 2, "owner": "kim", "can_edit": false,
  "created_at": "...", "updated_at": "..." }

// ChatResponse
{ "reply": "최종 답변",
  "steps": [ { "tool": "read_company_standard", "arguments": {"doc_id": "SEC-001"}, "result": "..." } ],
  "usage": { "prompt_tokens": 605, "completion_tokens": 92 },     // 루프 전체 합계
  "pii_masked": { "주민등록번호": 1 },                               // 마스킹 건수
  "blocked_tools": [ { "tool": "access__list_sites", "reason": "허용 부서: 부서A" } ],  // 요청자 권한 없어 제외
  "run_id": 42, "status": "success", "pending_approvals": [] }  // status=awaiting_approval 이면 승인 대기
```

---

## 7. 핵심 처리 흐름: `POST /conversations/{id}/chat`

```
0. 식별(get_current_user) → 대화 소유자 확인(404) → 에이전트 열람 권한 재확인(403)
1. 적용 한도(개별 > 전체 기본값) > 0 이고 오늘 사용량 ≥ 한도 → 감사(denied) 후 429
2. PII_MASKING 이면 사용자 메시지 마스킹 (이후 단계는 마스킹된 텍스트만 사용)
2-1. 에이전트 도구마다 tool_denial_reason(요청자, 정책) 판단 → 실행 가능 목록(usable)과 제외 목록(blocked)
     blocked 가 있으면 감사(tool.blocked). 모델에게는 usable 만 제공
3. 제목이 "새 대화"면 메시지 앞 40자로 변경 → user 메시지 저장(commit)
4. 대화 전체를 id 순으로 조회 → [system] + 이력 으로 messages 구성
5. 파라미터: model, tools(있으면), temperature(NULL 아니면), reasoning_effort(NULL·빈 값 아니면)
6. tool_context ← (요청 사용자, 세션, 에이전트, 대화)
7. 반복 (최대 MAX_AGENT_STEPS = 8):
     a. chat.completions.create → 토큰 누적
     b. tool_calls 없음 → assistant 저장 + 감사(chat, success, tokens) → 반환
     c. tool_calls 있음 → assistant(tool_calls) 저장
        각 호출: 인자 파싱 → usable 에 있으면 Tool.run, 없으면 거부 문자열 + 감사(tool.denied) → tool 메시지 저장
        (JSON 오류, 도구 예외도 "ERROR: ..." 문자열을 결과로 전달)
     d. commit
8. 상한 초과 → 고정 문구 저장·반환
9. 예외 → rollback(그 회차 미저장 메시지 폐기) → 감사(chat, error) → 502
```

### 7-1. 자동 라우팅: `POST /route` → `orchestrator.route_and_run`

```
1. 요청 메시지 마스킹 (라우터에도 개인정보를 보내지 않음)
2. agent_id 지정 → 열람 권한 확인 후 그 에이전트 (라우팅 생략)
   미지정 → ensure_token_budget("route") → choose_agent:
     a. 후보 = 요청자가 볼 수 있는 에이전트. 각 후보에 대해 요청자가 쓸 수 있는 도구 / 제외되는 도구 계산
        (후보 > ROUTER_MAX_CANDIDATES 이면 요청 단어와 겹치는 정도로 상위 N개)
     b. 라우터 모델 1회 호출: 후보 목록 + 요청 → select_agent(agent_id ∈ {0, 후보 id}, confidence, reason) 강제 호출
        프롬프트 규칙: 필요한 데이터 도구가 '제외되는 도구'에만 있으면 고르지 말 것, 맞는 게 없으면 0
     c. 감사 route (선택·확신도·사유·후보 수·토큰)
3. 선택 없음 또는 dry_run → 실행하지 않고 결과만 반환
4. 새 대화(source=route) 생성 → run_agent (§7: 요청자 기준 도구 필터가 다시 적용됨)
```

라우터가 잘못 고르더라도 실행 단계의 도구 권한이 다시 강제되므로, 권한 밖 데이터는 노출되지 않습니다.

### 7-2. 커넥터 동기화와 호출

```
동기화 (등록·연결 정보 수정·다시 불러오기)
1. mcp     : Client(streamable_http_client(url, http_client=헤더 포함)) → list_tools
             read_only = annotations.read_only_hint 이고 destructive_hint 아님
   openapi : GET 명세(인증 헤더 포함) → parse_openapi (GET만, allow_write면 쓰기 포함) → 호출 주소 결정
2. 성공: tools_cache 저장, status=ok / 실패: status=error + 메시지 (예외를 던지지 않음)
3. register: 기존 '<name>__*' 도구 해제 → enabled 면 tools_cache 로 Tool 생성
   (쓰기 = risk high, roles=("admin",) / 조회 = default_risk, default_roles, default_departments)
4. ensure_tool_policies: 새 도구만 정책 행 생성 (관리자가 바꾼 정책은 유지)

호출 (에이전트 실행 중 모델이 커넥터 도구를 부르면)
1. run_agent 가 요청자 기준 tool_denial_reason 통과한 도구만 실행 (내장 도구와 동일)
2. 클로저: build_headers(커넥터 사본, 요청자) → mcp call_tool / openapi httpx.request (20초)
   openapi: path 파라미터 치환(URL 인코딩), query, body(JSON)
3. 결과 문자열 (실패면 'ERROR: ...'), 8,000자 자름 → 감사 connector.call (인자 이름만)
```

### 7-3. 멀티 에이전트: `POST /orchestrate` → `multi_agent.orchestrate`

```
1. 요청 마스킹 → 새 작업(orchestrations) 생성 또는 기존 작업(본인 것만) 이어서
2. 후보 = router_candidates(요청자) → system 프롬프트에 에이전트 목록(쓸 수 있는/제외되는 도구 포함)
   도구 call_agent(agent_id ∈ 후보 id, task) 1개만 제공. 후보가 없으면 도구 없이 직접 답변
3. 반복 (최대 ORCH_MAX_ROUNDS = 6):
     a. ensure_token_budget("orchestrate") → 오케스트레이터 호출 → 토큰 누적
     b. tool_calls 없음 → 최종 답변
     c. call_agent 마다 _delegate:
          위임 횟수 ≥ ORCH_MAX_DELEGATIONS → limit / 후보 밖 agent_id → denied / task 빈 값 → error
          그 외: 새 대화(source=delegated, "[협업 #id] ...") → run_agent(요청자, task) (§7 그대로: 도구 권한·한도·감사)
          결과 JSON {agent, status, reply(6,000자), tools_called, blocked_tools} 을 tool 메시지로 전달
          run_agent 의 429 는 위로 전파 (작업 중단), 그 외 예외는 step.error 로 기록하고 계속
4. 성공: messages 저장(새 리스트 대입), tokens 누적, 감사 orchestrate(토큰=오케스트레이터분, 참여 에이전트, 위임 수, 실패 수)
   실패: rollback, messages 유지, status=error, 쓴 토큰은 감사(error)로 기록 후 예외 전파
```

- 에이전트 토큰은 각 위임의 감사 `chat`, 오케스트레이터 토큰은 `orchestrate`로 남아 둘 다 한도에 포함됩니다.
- `execute()`: 스케줄·웹훅 공통. 에이전트 지정 → `route_and_run(agent_id)`, 미지정 → `orchestrate`. 성공한 위임이 없으면 status `no_agent`.

### 7-4. 웹훅 수신: `POST /hooks/{id}`

```
1. 본문 읽기 → 웹훅 조회 + 토큰 해시 compare_digest. 실패(없는 웹훅 포함) → 감사 webhook.rejected → 401
2. 중지·소유자 비활성 403 / 크기 초과 413 / 최근 60초 이벤트 ≥ max_per_minute 429 (모두 감사 webhook.rejected)
3. parse_payload → webhook_events(accepted, 크기·최상위 키·IP) + 감사 webhook.receive
4. wait=false: BackgroundTasks 로 run_event_background(새 세션) → 202
   wait=true : run_in_threadpool(run_event) → 결과 반환
5. run_event: build_prompt(템플릿, payload) → execute(소유자, source=webhook, title="[웹훅] 이름")
   → success / no_agent / failed / skipped(429) + 참여 에이전트·토큰·작업 ID 기록, 감사 webhook.run
```

### 7-5. 데이터 플랫폼 호출 (권한은 데이터 플랫폼이 판단)

```
1. 플랫폼: 도구 사용 권한(기능 통제)만 확인 → 커넥터 클로저
2. build_headers: identity_secret_env 의 비밀값으로 JWT HS256 서명
   claims = {iss: agent-platform, iat, exp: +120s, sub: 아이디, name, dept, role, aud: 커넥터 이름, agent_id, conversation_id}
3. 데이터 플랫폼(MOCK): 서명·만료 검증(실패 401) → 자기 IAM 에서 사용자 조회(미등록·정지 403)
   → 서비스별 정책으로 allow / filter(행·항목 숨김, 마스킹) / deny(403 + policy·reason) → 결정 로그
4. 플랫폼: 401·403 → 감사 connector.call outcome=denied(http_status), 결과에 '우회하지 말고 사유 안내' 문구를 붙여 모델에 전달
```

### 7-6. 스케줄 실행: `scheduler.tick` (SCHEDULER_POLL_SECONDS마다)

```
1. enabled 이고 next_run_at ≤ now 인 스케줄 조회
2. 스케줄마다 next_run_at 을 다음 시각으로 조건부 UPDATE (WHERE next_run_at = 읽은 값)
   → 갱신 1건이면 이 워커가 실행권 획득 (once 는 next=NULL, enabled=false)
3. run_schedule: ScheduleRun(running) 기록 → 소유자 비활성이면 skipped
   → multi_agent.execute(소유자, prompt, agent_id, source=schedule, title="[스케줄] 이름")  (agent_id 없으면 멀티 에이전트)
   → success / no_agent / failed / skipped(429) 기록, 감사 schedule.run
```

- 엔드포인트는 동기 함수이고 FastAPI 스레드풀에서 실행됩니다. contextvar는 스레드풀로 복사됩니다.
- 문서 도구는 데이터 플랫폼 커넥터 도구입니다. 데이터 플랫폼이 서명 신원(요청자)으로 열람을 판단하므로 같은 에이전트라도 요청자에 따라 찾아지는 문서가 다릅니다.
- 에이전트에 `doc_collections`가 있으면 `run_agent`가 (1) system 프롬프트 끝에 검색 범위 안내를 붙이고 (2) 매개변수에 `collections`가 있는 도구를 실행할 때 인자를 `doc_collections`로 **덮어씁니다**(모델이 범위를 바꿀 수 없음). 열람 권한 판단과는 별개인 '에이전트 설정'입니다.

---

## 8. 도구 설계

```python
@tool(name, description, parameters=JSON Schema, risk="low"|"medium"|"high",
      roles=("admin",) | None, departments=("부서A",) | None)   # 기본 사용 권한 (None = 제한 없음)
def fn(**kwargs) -> str | JSON 직렬화 가능 값
    ctx = require_tool_context()   # 필요하면 요청 사용자·세션 사용
```

**사용 권한 판단** (`policy.tool_denial_reason`, 관리자도 예외 없음): `enabled=false` → 거부 / **개인 차단 → 거부 / 개인 허용 → 허용** / **보안 담당자 → 허용**(역할·부서 규칙 미적용) / `allowed_roles`가 있고 역할이 없으면 거부 / `allowed_departments`가 있고 부서가 없으면 거부. **부착**은 관리자는 모든 도구, 제작자는 본인이 실행 가능한 도구만 가능합니다.

| 도구 | risk | 기본 권한 | 기능 | 통제 |
|---|---|---|---|---|
| `get_current_time` | low | 전체 | 지정 시간대 현재 시각 | — |
| `calculator` | low | 전체 | `+ - * / // % **` | AST 화이트리스트 (`eval` 미사용) |
| `get_platform_status` | medium | **관리자** | 사용자·에이전트·대화 수, 오늘 토큰, 오늘 거부 건수 (실제 DB) | — |
| `fetch_url` | **high** | **관리자** | 공개 웹페이지 텍스트 (최대 8,000자, 15초) | 공인 IP만 허용, 리다이렉트 단계마다 검사(최대 5회) |

### 문서 (MOCK 데이터 플랫폼 `mock_systems/data_platform.py` + `dp_docstore.py`)

| 구분 | 내용 |
|---|---|
| 컬렉션 | `data_platform_seed/collections.json`: `standards`·`general`(회사 공용, owner_department 없음), `dept_a_manuals`·`dept_b_manuals`(부서) |
| 기본 문서 | `data_platform_seed/<컬렉션>/*.md` (frontmatter: title, classification, departments, owner, updated). 회사 표준 7종은 v0.6까지의 `backend/knowledge/standards`를 옮긴 것 (`DOC-001` 문서 작성 표준 → `WRT-001`로 ID 변경) |
| 올린 문서 | `data_platform_store/uploads.json`(메타·추출 본문) + `files/`(원본). ID `UP-0001`… |
| 본문 추출 | txt·md(UTF-8, md frontmatter 제거), pdf(pypdf, 스캔 이미지 불가), docx(python-docx). 5MB 제한 |
| 조각 | 빈 줄 기준 문단을 약 600자로 묶음, 조각마다 가장 가까운 마크다운 제목(section) |
| 검색 | 질문 낱말(2자 이상)마다 조각 본문·제목에서 등장 횟수, 한국어 조사·어미는 뒤에서 줄여 가며 일치(신고해야 → 신고). 제목 일치 2배. 형태소 분석·벡터 검색 없음 |
| API (에이전트, 서명 신원) | `GET /documents/collections`, `GET /documents/search?q=&collections=&limit=` → `{documents, passages[{doc_id, title, collection, classification, section, chunk, score, text}], hidden_count}`, `GET /documents/read/{doc_id}`(본문 6,000자), `GET /documents/my-access` |
| 포털 (사람, `X-DP-User` MOCK 로그인) | `GET /portal`(HTML), `GET /portal/api/me`, `POST /portal/api/upload`(multipart: collection, title, classification, departments, file), `DELETE /portal/api/docs/{id}` |
| 올리기 규칙 | DOC-U1 회사 공용 컬렉션은 `doc_admin` 역할만 · DOC-U2 부서 컬렉션은 그 부서만 · DOC-U3 내 열람 등급 초과 금지. 삭제는 올린 사람·`doc_admin`, 기본 문서 불가 |

### 범용 테이블 (MOCK 데이터 플랫폼 `mock_systems/data_platform.py` + `dp_tables.py`) — 2026-11-27 ~ 28

구동 테스트용 데이터를 자유롭게 넣기 위한 것. 고정 서비스(인사·영업·고객)와 달리 컬럼이 정해져 있지 않다. 사용법과 예시 데이터는 [DATA_PLATFORM_MOCK.md](DATA_PLATFORM_MOCK.md) 4~6절.

| 구분 | 내용 |
|---|---|
| 저장 | `data_platform_store/tables.db`(SQLite, `MOCK_DP_STORE_DIR` 로 위치 변경). 테이블 메타(이름·이름표·설명·컬럼·권한)와 행. 행은 JSON 한 줄씩이라 컬럼을 자유롭게 바꿀 수 있다. kv `seeded` = 이미 만든 기본 테이블 이름 목록 |
| 이름·한도 | 테이블·컬럼 이름은 글자(한글 포함)로 시작, 글자·숫자·`_`, 40자. 컬럼 형식 `text`·`number`. CSV 10MB, 테이블당 5만 행·100컬럼 |
| CSV | 첫 줄이 컬럼 이름. UTF-8·CP949 모두 읽음, 형식은 값을 보고 추론. 방식 `create`(새 테이블) · `append`(행 추가) · `replace`(전체 교체). 내려받기는 다시 올릴 수 있는 형식 |
| 권한(policy) | `access`: `all`(등록된 모든 사용자) / `restricted`(`allow` 의 사용자·부서·역할만) · `row_filter`: `none` / `department`(컬럼 값 = 내 부서) / `owner`(컬럼 값 = 내 아이디·사번·이름) · `columns`: 컬럼별 `mask`(글자는 첫 글자만, 숫자는 빈 값) / `hide`(컬럼 자체가 없음) · `full_access`: 제한 없이 전부 보는 사용자·부서·역할. 사용자·부서·역할은 데이터 플랫폼 IAM 기준 |
| 읽기 전용 SQL | 요청마다 **요청자에게 허용된 행·컬럼만 담은 임시 메모리 SQLite** 를 만들고 그 위에서 실행 → 숨긴 컬럼·걸러진 행은 WHERE·집계로도 알아낼 수 없다. SQL 에 이름이 나온 테이블만 싣는다. `SELECT`·`WITH` 로 시작하는 1문장만, authorizer 로 읽기 외 동작 차단, 3초 제한, 결과 500행·셀 2,000자 제한 |
| 정책 ID | TBL-1 테이블 조회 허용 · TBL-2 행 필터 · TBL-3 컬럼 마스킹·숨김 · SQL-1 읽기 전용(위반 403) · SQL-2 실행 오류(문법 오류·시간 초과 등). 공통 AUTH-1~3 은 다른 서비스와 같음 |
| API (에이전트, 서명 신원) | 하위 앱 `/tables` (명세 `/tables/openapi.json`, 커넥터 `dp_tables`): `GET /tables/tables`(`list_tables`: 볼 수 있는 테이블·컬럼·나에게 걸린 제한), `GET /tables/tables/{table}`(`describe_table`: 컬럼 + 예시 행 3건), `GET /tables/query?sql=&max_rows=`(`run_sql` → `{columns, rows, row_count, truncated, tables[{table, restrictions}], _access}`), `GET /tables/my-access`(`my_table_access`) |
| API (화면, MOCK 전용·인증 없음) | `GET·POST /console/tables`, `POST /console/tables/import`(CSV), `POST /console/tables-reset`, `GET /console/tables/{name}/rows`·`/export`, `PATCH·DELETE /console/tables/{name}`, `POST·DELETE …/columns`, `POST·PUT·DELETE …/rows` |
| 판단 기록 | `/audit/decisions?service=tables` 에 요청자·테이블·**실행한 SQL**·허용/필터/거부·행 수. (플랫폼 감사 로그 `connector.call` 에는 아직 인자 이름만 남는다 — DEVELOPMENT_LOG A21) |
| 기본 테이블 | `data_platform_seed/tables/tables.json`(이름·CSV 파일·이름표·컬럼 설명·권한) + `*.csv`. **이름별로 한 번만** 만든다: 새로 추가한 기본 테이블은 다음 시작 때 생기고, 화면에서 지운 것은 되살리지 않는다. `tables-reset` 은 전부 지우고 기본 테이블만 다시 만든다. 현재 9개: `voc_tickets`, `site_equipment`, `contracts`, 인사 분석용 `인사_부서`·`인사_직원`·`인사_근태`·`인사_휴가`·`인사_급여`·`인사_평가` |
| 데모 에이전트 | `setup_demo.py`: **[데모] 데이터 조회 (SQL)**(`SQL_PROMPT`), **[데모] 인사정보 분석**(`HR_PROMPT`, '인사_' 테이블만 쓰도록 프롬프트로 지시). 둘 다 `dp_tables` 도구 4개 |
| 테스트 | `tests/unit_dp_tables.py` 79개 (서버·GPT 불필요): CSV, 권한, 읽기 전용, 판단 기록, 인사 테이블 권한·집계 값, 이름별 기본 테이블 생성 |

---

## 9. 화면 설계

화면은 포털(9-1) 하나입니다. v0.12 까지 있던 Streamlit 화면(`frontend/`)은 2026-11-29 에 없애고, 그 화면들을 포털에 다시 만들었습니다(v0.14).

| 화면 (`web/src/pages`) | 대상 | 쓰는 API (§6) |
|---|---|---|
| 에이전트 채팅 `Chat.tsx` | 전체 | `/agents`, `/tools`, `/conversations/*`(스트림·승인), `/runs/*`(추적·피드백), `/files/{id}` |
| 멀티 에이전트 `MultiAgent.tsx` | 전체 | `/orchestrate`(스트림), `/orchestrations/*` |
| 스케줄 `Schedules.tsx` | 전체 | `/schedules/*` |
| 웹훅 `Webhooks.tsx` | 제작자·관리자 (보안 담당자 조회) | `/webhooks/*` |
| 커넥터 `Connectors.tsx` | 관리자, 제작자(등록 요청), 보안 담당자(조회) | `/connectors/*` |
| 대시보드 `Dashboard.tsx` | 관리자·보안 담당자 | `GET /dashboard`, `GET /feedback` |
| 관리자 `Admin.tsx` (탭 6개) | 관리자 (보안 담당자 조회 전용) | `/users`, `/users/{id}/permissions`·`tool-overrides`, `/tool-policies`, `/settings`, `/usage`, `/audit-logs` |

아직 화면이 없는 것: MOCK 데이터 플랫폼 시험 콘솔(`/console/call`·`/console/iam`·`/audit/decisions`), 에이전트의 모델·temperature·reasoning_effort 설정(API 로만).

---

### 9-1. 포털 (React, `web/`) — v0.10

플랫폼의 웹 화면. 설계 배경은 [FRONTEND_ARCHITECTURE.html](FRONTEND_ARCHITECTURE.html), 인증·권한은 [AUTH_AND_PERMISSIONS.html](AUTH_AND_PERMISSIONS.html).

- **구성**: React 19 + Vite 8 + TypeScript 6 + Ant Design 6 + React Router 8(라이브러리 방식, 기준 주소 `/app`) + TanStack Query 5. `npm run build` 결과(`web/dist`)를 백엔드가 `app.frontend("/app", …, fallback="index.html")` 로 내준다. 운영에 Node 서버 없음. 개발은 Vite 개발 서버(:5173)가 `/app/` 밖의 요청을 백엔드로 넘긴다.
- **인증**: `POST /auth/login` → 세션 쿠키 `ap_session`(HttpOnly, SameSite=Strict). `security.get_current_user` 는 X-API-Key → X-User(mock) → 쿠키 순으로 본다. 쿠키 인증의 변경 요청은 `security.same_origin`(Sec-Fetch-Site, 없으면 Origin 을 Host·`PORTAL_ORIGINS` 와 비교)을 통과해야 한다. 세션은 `web_sessions`(토큰 해시, 사용자, 만료, 키 표식).
- **화면** (`web/src/pages`): Login, Chat, MultiAgent, Playground, Agents, Schedules, Webhooks, Connectors, Approvals(MCP 공개 승인), Connections(MCP 연결), Users(MCP 허용), Dashboard, Admin, DataPlatform·MockData. 호출은 `lib/api.ts`, 스트림(SSE, POST)은 `lib/sse.ts` 가 `fetch` 로 직접 읽는다. 메뉴와 경로는 `App.tsx` 한 곳(역할별 표시 여부 `show`, 권한 없는 주소는 403 화면).
- **마크다운 표시** (`components/Common.tsx` 의 `Md`, 모양은 `components/markdown.css`): 모델이 쓴 글은 채팅·멀티 에이전트·플레이그라운드·실행 결과 미리보기 어디서나 `Md` 로 그린다. react-markdown + remark-gfm(표·취소선·할 일 목록·주소 자동 링크). 마크다운 안의 HTML 은 실행하지 않고 이미지는 그리지 않는다. 사용자가 입력한 글은 바꾸지 않고 그대로 보여 준다.
- **채팅 공통 부품** (`components/Chat.tsx`): 말풍선, 입력칸(Enter 보내기·중단 버튼), 진행 상황, 파일 내려받기 링크(`/files/{id}`, 같은 출처 쿠키), 답변 아래 👍/👎·실행 추적(`RunFooter`). 실행 중에는 보내기 직전의 대화 + 스트림으로 받은 글자를 보여 주고, 끝나면 서버의 대화를 다시 읽는다. 대화·작업 번호는 주소(`?agent=&c=`, `?o=`)에 둔다.
- **차트** (`components/Charts.tsx`): 차트 라이브러리 없이 SVG·CSS 로 그린다. 모두 한 계열(색 하나, 범례 없음), 마우스를 올리면 값 표시, 같은 값은 '일별 수치' 표로도 제공.
- **플레이그라운드** (`routers/playground.py`): 로그인한 사용자에게 10분짜리 접근 토큰(`mcp_oauth.issue_playground_token`, client_id `portal-playground`)을 발급하고 MCP 클라이언트로 `{MCP_PUBLIC_URL}/mcp` 를 호출한다 → Bearer 인증·호출 제한·권한·감사가 외부 클라이언트와 같다. 이 client_id 로 온 호출만 승인 전인 내 에이전트를 볼 수 있다(`policy.can_use_agent_via_mcp(preview=True)`). 대화형(`/playground/chat`)은 OpenAI **Responses API** 로 모델에게 MCP 도구를 함수로 주고, 이벤트 `start · reasoning(source: summary|stated) · tool_call · tool_result(traces 포함) · answer · done` 를 SSE 로 낸다. 에이전트 실행 자체는 기존대로 Chat Completions.
- **MCP 공개** (`routers/agents.py`): `agents.mcp_status`(none·pending·approved·rejected) + 승인 당시 도구·문서 범위 지문(`mcp_approved_hash`). `policy.mcp_published` = 승인됨 + 지문 일치. MCP 서버의 목록·호출·멀티 에이전트 후보가 이 조건으로 걸러진다.
- **데이터 플랫폼 (MOCK)**: 브라우저가 MOCK 데이터 플랫폼(:9203 `/console/data*`, 범용 테이블은 `/console/tables*`)을 직접 호출한다(그 서버에 CORS 허용). 범용 테이블의 저장·권한 적용·읽기 전용 SQL 은 `mock_systems/dp_tables.py`, 에이전트용 조회 API 는 `/tables/*`(커넥터 `dp_tables`). 백엔드는 중계하지 않는다 — 플랫폼은 데이터 접근에 관여하지 않는다는 원칙 유지.
- **응답 헤더**: `/app` 응답에 CSP(`default-src 'self'`, mock 모드에서만 `connect-src` 에 MOCK 데이터 플랫폼 주소 추가), X-Frame-Options DENY.

## 10. 설정 및 배포

| 환경변수 | 기본값 | 사용처 |
|---|---|---|
| `GPT_API` | (필수) | 백엔드 |
| `GPT_MODEL` / `GPT_REASONING_EFFORT` | `gpt-6-luna` / `none` | 백엔드 |
| `GPT_BASE_URL` | 없음 | 백엔드 |
| `DATABASE_URL` | `sqlite:///<backend>/agent_platform.db` (PostgreSQL: `postgresql+psycopg://…`) | 백엔드 |
| `DB_AUTO_CREATE` | `true` — PostgreSQL DB가 없으면 시작 시 생성. 운영은 `false` | 백엔드 |
| `MAX_AGENT_STEPS` | `8` | 백엔드 |
| `AUTH_MODE` | `mock` (`api_key` = X-API-Key만) | 백엔드 |
| `ADMIN_API_KEY` | 없음 (`api_key` 모드에서 자동 생성 → `backend/initial_admin_key.txt`) | 백엔드 |
| `PII_MASKING` | `true` | 백엔드 |
| `DAILY_TOKEN_LIMIT` | `200000` — **초기값**. 최초 실행 시 `settings`로 복사, 이후 관리자 화면에서 변경 | 백엔드 |
| `DOCS_CONNECTOR` | `dp_docs` | 백엔드 (`/doc-collections`가 쓰는 문서 커넥터) |
| `GPT_ROUTER_MODEL` / `GPT_ROUTER_REASONING_EFFORT` | `GPT_MODEL` / `GPT_REASONING_EFFORT` | 백엔드 (라우터) |
| `ROUTER_MAX_CANDIDATES` | `30` | 백엔드 (라우터) |
| `SCHEDULER_ENABLED` / `SCHEDULER_POLL_SECONDS` | `true` / `15` | 백엔드 (스케줄 실행기) |
| `GPT_ORCH_MODEL` / `GPT_ORCH_REASONING_EFFORT` | 라우터 값과 같음 | 백엔드 (멀티 에이전트 오케스트레이터) |
| `ORCH_MAX_ROUNDS` / `ORCH_MAX_DELEGATIONS` | `6` / `8` | 백엔드 (멀티 에이전트 상한) |
| `ORCH_MAX_PARALLEL` | `4` (SQLite 면 항상 1) | 백엔드 (한 번에 맡긴 위임의 동시 실행 수) |
| `CONNECTOR_ALLOWED_HOSTS` | `127.0.0.1,localhost` — **초기값**. 이후 커넥터 화면에서 변경(설정 `connector_allowed_hosts`) | 백엔드 (커넥터 허용 주소) |
| `WEBHOOK_MAX_BYTES` | `32768` | 백엔드 (웹훅 본문 최대 크기) |
| (커넥터별) `secret_env`·`identity_secret_env`에 적은 이름 | 예: `MOCK_ACCESS_TOKEN`, `MOCK_DP_IDENTITY_SECRET` | 백엔드 — 커넥터 비밀값·신원 서명 비밀값 |
| `BACKEND_URL` | `http://127.0.0.1:8000` | 테스트·데모 스크립트 (`tests/`, `setup_demo.py`, `send_event.py`) |
| `DATA_PLATFORM_URL` | `http://127.0.0.1:9203` | 백엔드 (mock 모드에서 포털이 부를 MOCK 데이터 플랫폼 주소, CSP `connect-src`), `setup_demo.py` |

| 구성 | 현재 |
|---|---|
| 바인딩 | `run_all.cmd`: 백엔드 `127.0.0.1:8000` / `run_backend.ps1`: `0.0.0.0:8000` (`-BindHost -Port`) |
| 프로세스 | 백엔드 uvicorn 1개 (`run_backend.ps1` 은 `--reload` 개발 모드). 포털은 빌드본(`web/dist`)을 백엔드가 제공 |
| 시작 시 | `init_db()`(PostgreSQL이면 DB가 없을 때 생성(`DB_AUTO_CREATE`) + 테이블 생성 + nullable 컬럼 자동 추가) → `bootstrap()`. 모두 "없을 때만 생성"이라 반복 실행해도 안전합니다. ① 사용자가 없으면 관리자를 만들고 기존 에이전트를 이관 ② mock 모드면 테스트 사용자 5명, 데모 에이전트 4개(1회만) ③ 도구 정책 기본값 ④ 토큰 한도 초기값 ⑤ 커넥터 도구 등록(마지막 동기화 결과) + 삭제된 커넥터의 권한 행 정리 → 스케줄 실행기 시작 |
| 통신 | HTTP (TLS 없음) |

---

## 11. 보안 현황

거버넌스 통제 항목, 권한 매트릭스, 알려진 한계, 로드맵은 [GOVERNANCE.md](GOVERNANCE.md)에 정리했습니다. 설계상 중요한 점은 다음과 같습니다.

- **권한 판단은 `policy.py`에만 둡니다.** 라우터와 도구는 이 함수를 호출만 합니다.
- **데이터 접근 권한은 플랫폼이 판단하지 않습니다.** 플랫폼의 `policy.py`는 '기능(도구)을 쓸 수 있나'만 판단하고, '어떤 데이터를 볼 수 있나'는 데이터 플랫폼이 서명 신원 토큰으로 판단합니다. v0.7부터 예외 없음 (내장 표준 문서 제거). `users.clearance` 컬럼은 남아 있지만 쓰지 않습니다.
- **SSO 교체 지점은 `security.get_current_user` 하나입니다.** 반환 타입(`User`)만 유지하면 나머지 코드는 바뀌지 않습니다. 이때 부서는 IdP·HR 값으로 동기화해야 부서 기반 도구 권한이 의미가 있습니다.
- **남은 고위험 항목**: mock 식별(L1), HTTP 평문(L2), 네트워크 노출(L3), 대외비 데이터의 외부 LLM 전송(L8), 부서 정보 수동 관리(L11).

## 12. 알려진 한계 (기능)

- 대화 이력 전체를 매번 전송합니다(길이 제한·요약 없음).
- 스트리밍은 SSE 한 방향입니다. 응답을 받던 연결이 끊기면(포털의 '중단' 포함) 실행을 멈추고 추적에 '연결 끊김'으로 남기며, 그때까지 끝난 모델 호출의 토큰은 감사 기록에 남겨 일일 한도에 집계합니다(이미 실행한 도구 결과는 대화에 저장됨, 끝나지 않은 모델 호출의 토큰은 알 수 없어 빠짐). 호출하는 쪽의 타임아웃은 넉넉히 잡습니다(멀티 에이전트는 수 분이 걸릴 수 있음).
- 멀티 에이전트 위임 중에는 승인이 필요한 도구를 쓰지 않습니다(사람에게 물을 수 없음). 그런 작업은 에이전트 채팅에서 직접 승인 후 실행합니다.
- 한 번에 맡긴 위임은 동시에 실행합니다(PostgreSQL, 최대 `ORCH_MAX_PARALLEL`). SQLite 로 띄우면 순서대로 실행합니다. 오케스트레이터 입력에 후보 에이전트 목록 전체가 들어가 요청당 수천 토큰을 씁니다(개발 DB, 에이전트 약 10개 기준 1회 판단 8천 토큰 내외).
- 웹훅 백그라운드 실행은 백엔드 프로세스 안(BackgroundTasks)에서 돌고, 재시작하면 실행 중이던 이벤트는 `running`으로 남습니다(재시도 큐 없음).
- MOCK 데이터 플랫폼 문서 검색은 단순 키워드 빈도 방식입니다(형태소 분석·벡터 검색 없음). 실제 데이터 플랫폼의 검색 품질과 다를 수 있습니다.
- PostgreSQL은 18.6에서 전체 테스트로 검증했습니다. 마이그레이션 도구(Alembic)는 쓰지 않으므로 스키마 변경은 nullable 컬럼 추가만 자동이고, 이름·타입 변경은 수동입니다.
- `GPT_BASE_URL`은 코드상 지원하지만 실제로 검증하지 않았습니다.
- `gpt-6-luna`는 도구를 쓸 때 추론(`reasoning_effort` low 이상)을 쓸 수 없습니다. Responses API로 옮겨야 합니다.

## 13. 확장 설계 방향

| 기능 | 설계 방향 |
|---|---|
| SSO | `get_current_user`에서 OIDC 토큰 검증 → `User` 조회·자동 생성(부서는 IdP 속성) |
| 데이터 플랫폼 | 커넥터 + 서명 신원 토큰으로 연결(데이터 권한은 데이터 플랫폼). 신원 전달은 HMAC 공유 비밀 → 비대칭 서명(JWKS) 또는 OAuth 토큰 교환으로 강화. 문서 검색(조각·벡터)·올리기도 데이터 플랫폼이 제공하고, 플랫폼은 커넥터로 검색만 |
| 멀티 에이전트 고도화 | 후보 사전 선별(임베딩), 고정 순서 워크플로 정의, 위임 중 승인(오케스트레이터 일시 정지·재개) |
| 웹훅 신뢰성 | 작업 큐(재시도·중복 제거), HMAC 본문 서명(`X-Signature`) 옵션, 발신 IP 허용 목록 |
| 추론 + 도구 | `runtime.py`를 Responses API(`/v1/responses`)로 이전. 메시지 저장 형식도 함께 변경 |
| 감사 로그 외부 전송 | `audit.record()`에서 SIEM으로 동시 전송 |
