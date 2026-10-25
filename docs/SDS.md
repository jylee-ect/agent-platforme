# 소프트웨어 설계 명세서 (SDS) — Agent Platform

| 항목 | 내용 |
|---|---|
| 문서 버전 | 0.4 |
| 작성일 | 2026-10-25 |
| 대상 시스템 버전 | v0.4.0 |
| 관련 문서 | [SRS.md](SRS.md), [GOVERNANCE.md](GOVERNANCE.md), [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md) |

| 버전 | 변경 |
|---|---|
| 0.1 | MVP: 에이전트 CRUD, 대화, 도구 루프 |
| 0.2 | 인증·권한·감사(거버넌스 1단계), 표준 문서(llms.txt MOCK), 에이전트 목록 검색·필터, 라우터 분리, `reasoning_effort`, 기본 모델 `gpt-6-luna` |
| 0.3 | `AUTH_MODE=mock`(테스트 사용자 선택), 도구 사용 권한(역할·부서·사용 중지)을 DB 정책으로 전환, 토큰 한도를 DB 설정(전체·개별)으로 전환, MOCK 부서·관리자 도구 3종, 데모 에이전트 |
| 0.4 | 자동 라우팅(`orchestrator.py`, `POST /route`), 스케줄(`scheduler.py`, `/schedules`), 개인별 도구 권한(`user_tool_overrides`), 에이전트 개인 공유(`agents.shared_users`), 관리자 대시보드(`GET /dashboard`), 프론트 `views/` 분리 |

---

## 1. 요약

1. **구조**: Streamlit UI(:8501) → FastAPI 백엔드(:8000) → OpenAI Chat Completions API. UI는 REST로만 백엔드를 호출합니다.
2. **식별·권한**: 사용자는 `X-User`(mock 모드, 테스트용)나 `X-API-Key`(외부 연동)로 식별합니다. 접근 판단은 모두 `policy.py`에서 합니다. 대상은 역할, 에이전트 공개 범위, 문서 열람 등급, **도구 사용 권한(역할·부서·사용 중지)** 입니다.
3. **실행**: `runtime.run_agent()`는 다음 순서로 처리합니다.
   - 토큰 한도 확인 (DB 설정)
   - 개인정보 마스킹
   - **요청자가 쓸 수 없는 도구 제외**
   - GPT ↔ 도구 반복 (최대 8회)
   - 감사 기록
4. **정책은 데이터**: 도구 권한(`tool_policies`, 개인별 `user_tool_overrides`)과 토큰 한도(`settings`, `users.daily_token_limit`)는 DB에 두고 관리자 API·화면으로 바꿉니다.
5. **자동 라우팅·스케줄**: `orchestrator.route_and_run()`이 요청자 권한 기준 후보를 만들고, 라우터 모델이 `select_agent` 함수 호출로 1개를 고른 뒤 같은 `run_agent()`로 실행합니다. 스케줄 실행기(백엔드 스레드)도 같은 함수를 소유자 권한으로 호출합니다.
6. **지식**: 표준 문서는 `llms.txt` 인덱스와 마크다운 파일(MOCK)로 제공합니다. `knowledge.get_source()`만 바꾸면 데이터 플랫폼으로 교체할 수 있습니다.
7. **데이터**: SQLite 테이블 10개(users, agents, conversations, messages, audit_logs, tool_policies, user_tool_overrides, settings, schedules, schedule_runs). 메시지는 OpenAI 형식 그대로 저장하고, 감사 로그에는 본문 없이 메타데이터만 저장합니다.

---

## 2. 아키텍처

```
 브라우저 ──HTTP──▶ Streamlit (frontend/) :8501
                    app.py ─ api.py  (세션의 API 키를 X-API-Key 로 전송)
                         │ REST (JSON)
                         ▼
 ┌──────────────── FastAPI (backend/app/) :8000 ───────────────────────────┐
 │ main.py ─ 미들웨어(접속 IP → context) ─ 라우터                           │
 │   routers/ users · agents · conversations · knowledge · governance      │
 │        │ Depends                                                        │
 │   security.py (API 키 → User, 역할 검사)   policy.py (모든 접근 판단)     │
 │        │                                                                │
 │   runtime.py ── 토큰 한도 ─ guardrails(마스킹) ─ GPT 루프 ─ audit         │
 │        │  ToolContext(요청 사용자) contextvar                    ┌──────────────┐
 │        ├──▶ tools/ builtin (시각·계산·fetch_url[SSRF 차단]) ────┼─▶ 공개 웹    │
 │        ├──▶ tools/ knowledge_tools ──▶ knowledge.py ──▶ llms.txt + *.md (MOCK)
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
| HTTP | httpx(도구), requests(프론트·테스트) | 0.28.1 / 2.34.2 |
| 프론트 | Streamlit | 1.66.1 |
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
| `knowledge.py` | `LocalLlmsTxtSource`: llms.txt 파싱, 등급 필터링, 본문 조회, 키워드 검색. `get_source()` |
| `runtime.py` | `run_agent()`(§7), `ensure_token_budget()`(한도 확인, 라우팅·스케줄도 사용) |
| `orchestrator.py` | `router_candidates`(요청자가 볼 수 있는 에이전트 + 쓸 수 있는/제외되는 도구, 많으면 키워드 선별), `choose_agent`(라우터 모델 1회 호출, 감사 `route`), `route_and_run`(선택 → 새 대화 → `run_agent`) |
| `scheduler.py` | `compute_next_run`, `run_schedule`(소유자 권한 실행, 결과 기록), `tick`(조건부 UPDATE로 선점 후 실행), `SchedulerThread` |
| `routers/*.py` | REST 엔드포인트 (§6) |
| `tools/registry.py` | `Tool`(name, description, parameters, func, risk, **roles, departments** = 기본 사용 권한), `REGISTRY`, `@tool` |
| `tools/builtin.py` | `get_current_time`, `calculator`, `fetch_url` + `check_public_url`(SSRF) |
| `tools/knowledge_tools.py` | `list_company_standards`, `search_company_standards`, `read_company_standard` |
| `tools/mock_tools.py` | MOCK: `get_security_alarm_summary`(부서A), `get_sales_pipeline`(부서B), `get_platform_status`(관리자) |
| `manage.py` | CLI: `list-users`, `create-user`, `rotate-key` |
| `frontend/api.py` | REST 클라이언트. `set_identity(username | api_key)`, 오류를 `ApiError(status)`로 변환 |
| `frontend/ui_common.py` | 공통 라벨, `show_error`, `scope_label`, `render_messages` |
| `frontend/views/` | `routing.py`(자동 라우팅), `schedules.py`(스케줄), `dashboard.py`(대시보드), `permissions.py`(관리자 → 개인별 권한) |
| `frontend/app.py` | 화면 (§9) |

---

## 5. 데이터 모델

```
users 1 ──< agents (owner_id)          audit_logs (user_id·username 사본, FK 없음)
users 1 ──< conversations (user_id)
agents 1 ──< conversations 1 ──< messages
```

- 에이전트를 삭제하면 소속 대화와 메시지도 삭제됩니다(ORM cascade, 다른 사용자의 대화 포함).
- 사용자는 소유한 에이전트나 대화가 있으면 삭제할 수 없고(409), 비활성화로 처리합니다.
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
| schedules | owner_id, name, prompt, agent_id(NULL = 자동 라우팅), schedule_type(once·interval·daily), run_at, interval_minutes, daily_time("HH:MM" 현지), enabled, **next_run_at**(UTC, index), last_run_at, last_status | 사용자 삭제 시 함께 삭제 |
| schedule_runs | schedule_id, trigger(scheduler·manual), started_at, finished_at, status(success·no_agent·failed·skipped), agent_id·agent_name, route_reason, confidence, conversation_id, reply_preview(500자), tokens, error | `conversation_id`·`route_reason`·`reply_preview`는 API에서 소유자에게만 반환 |

### 기타 컬럼 추가

| 테이블 | 컬럼 | 설명 |
|---|---|---|
| agents | shared_users JSON NULL | 개인 공유 대상 아이디 목록 |
| conversations | source VARCHAR(20) NULL | chat(NULL) · route · schedule |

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
| action (index) | `chat`, `agent.create`, `knowledge.read` 등. 전체 목록은 GOVERNANCE §4 |
| target_type, target_id | 예: `agent:3`, `document:SEC-001` |
| outcome | `success` / `denied` / `error` |
| tokens | chat의 토큰 합계 (사용량·한도 계산에 사용) |
| detail (JSON) | 메타데이터 (에이전트 ID, 모델, 호출 도구, 마스킹 건수 등). **대화 본문 없음** |
| client_ip | 요청 IP |

---

## 6. API 명세

Base URL: `http://<host>:8000` · 형식: JSON · 식별: `X-User`(mock 모드) 또는 `X-API-Key` 헤더 (`/health`, `/auth/personas` 제외) · Swagger: `/docs`(Authorize)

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
| DELETE | `/users/{id}` | admin | 소유 에이전트·대화가 없을 때만 (아니면 409) |

### 에이전트·도구 (`routers/agents.py`)

| 메서드 | 경로 | 권한 | 설명 |
|---|---|---|---|
| GET | `/tools` | 전체 | 도구 목록 + `risk`, `allowed_roles`, `allowed_departments`, `enabled`, `can_use`·`denial_reason`(내가 실행 가능한지·이유), `can_attach` |
| GET | `/agents?q=&tool=&mine=` | 전체 | **볼 수 있는 에이전트만**. `q`=이름·설명 검색, `tool`=도구 이름, `mine`=내 소유만 |
| POST | `/agents` | builder·admin | 생성 (소유자 = 요청자, 기본 private). 400 미등록 도구, 403 권한 밖 도구(제작자는 본인이 실행 가능한 도구만), 409 이름 중복 |
| GET | `/agents/{id}` | 볼 수 있는 사용자 | |
| PATCH | `/agents/{id}` | 소유자·admin | **새로 추가하는** 도구만 권한 검사 (기존 도구는 유지 가능) |
| DELETE | `/agents/{id}` | 소유자·admin | 204 |

### 자동 라우팅 (`routers/routing.py`)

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

### 대화 (`routers/conversations.py`) — 모두 본인 대화만

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/conversations?agent_id=&source=&limit=` | 내 대화 목록 (최신순). `source=route`로 자동 라우팅 대화만 |
| POST | `/conversations` | `{agent_id, title?}`. 볼 수 없는 에이전트면 404 |
| DELETE | `/conversations/{id}` | 204 |
| GET | `/conversations/{id}/messages` | 메시지 (저장순) |
| POST | `/conversations/{id}/chat` | `{message}` → `ChatResponse`. 403 에이전트 권한 상실, **429 일일 토큰 한도**, 500 `GPT_API` 없음, 502 실행 실패 |

### 표준 문서 (`routers/knowledge.py`) — 모두 요청자 열람 등급으로 필터링

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/knowledge/llms.txt` | 열람 가능한 문서만 담은 llms.txt (text/plain) |
| GET | `/knowledge/docs` | 문서 메타데이터 목록 |
| GET | `/knowledge/docs/{doc_id}` | 본문. 등급 밖이면 403(감사 기록) |
| GET | `/knowledge/search?q=` | 키워드 검색 (상위 5건, 발췌문 포함) |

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
  "blocked_tools": [ { "tool": "get_security_alarm_summary", "reason": "허용 부서: 부서A" } ] }  // 요청자 권한 없어 제외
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

### 7-2. 스케줄 실행: `scheduler.tick` (SCHEDULER_POLL_SECONDS마다)

```
1. enabled 이고 next_run_at ≤ now 인 스케줄 조회
2. 스케줄마다 next_run_at 을 다음 시각으로 조건부 UPDATE (WHERE next_run_at = 읽은 값)
   → 갱신 1건이면 이 워커가 실행권 획득 (once 는 next=NULL, enabled=false)
3. run_schedule: ScheduleRun(running) 기록 → 소유자 비활성이면 skipped
   → route_and_run(소유자, prompt, agent_id, source=schedule, title="[스케줄] 이름")
   → success / no_agent / failed / skipped(429) 기록, 감사 schedule.run
```

- 엔드포인트는 동기 함수이고 FastAPI 스레드풀에서 실행됩니다. contextvar는 스레드풀로 복사됩니다.
- 표준 문서 도구는 `tool_context.user.clearance`로 열람을 판단합니다. 따라서 같은 에이전트라도 요청자에 따라 볼 수 있는 문서가 다릅니다.

---

## 8. 도구 설계

```python
@tool(name, description, parameters=JSON Schema, risk="low"|"medium"|"high",
      roles=("admin",) | None, departments=("부서A",) | None)   # 기본 사용 권한 (None = 제한 없음)
def fn(**kwargs) -> str | JSON 직렬화 가능 값
    ctx = require_tool_context()   # 필요하면 요청 사용자·세션 사용
```

**사용 권한 판단** (`policy.tool_denial_reason`, 관리자도 예외 없음): `enabled=false` → 거부 / **개인 차단 → 거부 / 개인 허용 → 허용** / `allowed_roles`가 있고 역할이 없으면 거부 / `allowed_departments`가 있고 부서가 없으면 거부. **부착**은 관리자는 모든 도구, 제작자는 본인이 실행 가능한 도구만 가능합니다.

| 도구 | risk | 기본 권한 | 기능 | 통제 |
|---|---|---|---|---|
| `get_current_time` | low | 전체 | 지정 시간대 현재 시각 | — |
| `calculator` | low | 전체 | `+ - * / // % **` | AST 화이트리스트 (`eval` 미사용) |
| `list_company_standards` | medium | 전체 | 열람 가능한 문서 인덱스(llms.txt) | 요청자 등급 필터 |
| `search_company_standards` | medium | 전체 | 키워드 검색 → ID·발췌 | 요청자 등급 필터 |
| `read_company_standard` | medium | 전체 | 문서 본문 | 등급 밖이면 거부 문자열 + 감사(denied) |
| `get_security_alarm_summary` | medium | **부서A** | MOCK 관제 알람 (날짜 기반 고정 난수) | — |
| `get_sales_pipeline` | medium | **부서B** | MOCK 영업 파이프라인 | — |
| `get_platform_status` | medium | **관리자** | 사용자·에이전트·대화 수, 오늘 토큰, 오늘 거부 건수 (실제 DB) | — |
| `fetch_url` | **high** | **관리자** | 공개 웹페이지 텍스트 (최대 8,000자, 15초) | 공인 IP만 허용, 리다이렉트 단계마다 검사(최대 5회) |

### 지식 소스 (`knowledge.py`)

- `llms.txt` 형식: `# 제목` / `> 요약` / `## 섹션` / `- [문서 제목](파일.md): 설명`
- 문서 ID는 파일명(확장자 제외). 폴더 밖 경로나 없는 파일은 무시합니다.
- 문서 frontmatter: `classification`(없으면 confidential), `owner`, `version`, `updated`
- 호출할 때마다 파일을 다시 읽습니다. 문서를 고치면 재시작 없이 반영됩니다.
- **교체 방법**: `list_docs(user)`, `index_text(user)`, `get(doc_id, user)`, `search(q, user)` 네 메서드를 가진 클래스를 만들고 `get_source()`가 그 클래스를 반환하게 바꿉니다.

---

## 9. 화면 설계 (Streamlit)

| 화면 | 대상 | 구성 |
|---|---|---|
| 로그인 (사이드바) | 전체 | mock 모드: **테스트 사용자 선택**(바꾸면 즉시 전환, 대화 선택 상태 초기화) / api_key 모드: 키 입력 |
| 사이드바 | 전체 | 이름·역할·부서·열람 등급, 오늘 토큰 사용량/적용 한도 진행바, 메뉴 |
| **자동 라우팅** (첫 화면) | 전체 | 요청 입력 → 선택 결과 카드(에이전트·확신도·이유, 미리보기 여부), 제외 도구 경고, 검토 후보 목록, 답변. 이어지는 질문은 같은 대화. 사이드바: 새 요청, 최근 라우팅 대화. 미리보기 토글 |
| 채팅 | 전체 | 에이전트 선택, 새 대화, 대화 목록, **내 권한으로 제외되는 도구 경고**, "AI 답변은 초안" 안내, 메시지·도구 호출 내역, 토큰 토스트, 마스킹 경고 |
| **스케줄** | 전체 | 새 스케줄(이름·요청·에이전트 또는 자동 선택·매일/주기/한 번), 목록 표, 선택 → 지금 실행·사용/중지·삭제, 실행 이력, 최근 결과(소유자만). 관리자는 전체 보기 토글 |
| **대시보드** | admin | 기간(7·14·30일), KPI 타일 8개, 일별 토큰(선)·채팅(막대), 부서별 토큰·에이전트별 채팅·권한 거부 유형·라우팅 결과(가로 막대, 모두 단일 계열), 사용자 상위 10, 한도 80% 이상, 최근 오류 |
| 에이전트 | 전체 (제작은 builder 이상) | 검색·"내 에이전트만", 생성 폼(공개 범위, 부착 가능한 도구만), 수정 권한이 없으면 읽기 전용, 도구 사용 권한 표 |
| 표준 문서 | 전체 | MOCK 안내, 문서 탭, 검색 탭, llms.txt 탭 |
| 관리자 | admin | **사용자**(추가, 역할·부서·등급·활성 수정, 외부 연동 키 발급) / **개인별 권한**(사용자 선택 → 도구별 개인 설정 표 편집, 개별 토큰 한도, 볼 수 있는 에이전트와 이유) / **도구 권한**(허용 역할·부서, 사용 중지) / **토큰 한도**(전체 기본값, 오늘 사용률) / **사용량**(최근 N일) / **감사 로그**(동작·결과 필터) |

---

## 10. 설정 및 배포

| 환경변수 | 기본값 | 사용처 |
|---|---|---|
| `GPT_API` | (필수) | 백엔드 |
| `GPT_MODEL` / `GPT_REASONING_EFFORT` | `gpt-6-luna` / `none` | 백엔드 |
| `GPT_BASE_URL` | 없음 | 백엔드 |
| `DATABASE_URL` | `sqlite:///<backend>/agent_platform.db` | 백엔드 |
| `MAX_AGENT_STEPS` | `8` | 백엔드 |
| `AUTH_MODE` | `mock` (`api_key` = X-API-Key만) | 백엔드 |
| `ADMIN_API_KEY` | 없음 (`api_key` 모드에서 자동 생성 → `backend/initial_admin_key.txt`) | 백엔드 |
| `PII_MASKING` | `true` | 백엔드 |
| `DAILY_TOKEN_LIMIT` | `200000` — **초기값**. 최초 실행 시 `settings`로 복사, 이후 관리자 화면에서 변경 | 백엔드 |
| `KNOWLEDGE_DIR` | `backend/knowledge/standards` | 백엔드 |
| `GPT_ROUTER_MODEL` / `GPT_ROUTER_REASONING_EFFORT` | `GPT_MODEL` / `GPT_REASONING_EFFORT` | 백엔드 (라우터) |
| `ROUTER_MAX_CANDIDATES` | `30` | 백엔드 (라우터) |
| `SCHEDULER_ENABLED` / `SCHEDULER_POLL_SECONDS` | `true` / `15` | 백엔드 (스케줄 실행기) |
| `BACKEND_URL` | `http://127.0.0.1:8000` | 프론트 |

| 구성 | 현재 |
|---|---|
| 바인딩 | 백엔드 `0.0.0.0:8000`, 프론트 `0.0.0.0:8501` (`run_*.ps1 -BindHost -Port`) |
| 프로세스 | 백엔드 uvicorn `--reload`(개발 모드), 프론트 `--server.headless true` |
| 시작 시 | `init_db()`(테이블 생성 + nullable 컬럼 자동 추가) → `bootstrap()`. 모두 "없을 때만 생성"이라 반복 실행해도 안전합니다. ① 사용자가 없으면 관리자를 만들고 기존 에이전트를 이관 ② mock 모드면 테스트 사용자 4명, 데모 에이전트 3개(1회만) ③ 도구 정책 기본값 ④ 토큰 한도 초기값 |
| 통신 | HTTP (TLS 없음) |

---

## 11. 보안 현황

거버넌스 통제 항목, 권한 매트릭스, 알려진 한계, 로드맵은 [GOVERNANCE.md](GOVERNANCE.md)에 정리했습니다. 설계상 중요한 점은 다음과 같습니다.

- **권한 판단은 `policy.py`에만 둡니다.** 라우터와 도구는 이 함수를 호출만 합니다.
- **SSO 교체 지점은 `security.get_current_user` 하나입니다.** 반환 타입(`User`)만 유지하면 나머지 코드는 바뀌지 않습니다. 이때 부서는 IdP·HR 값으로 동기화해야 부서 기반 도구 권한이 의미가 있습니다.
- **남은 고위험 항목**: mock 식별(L1), HTTP 평문(L2), 네트워크 노출(L3), 대외비 데이터의 외부 LLM 전송(L8), 부서 정보 수동 관리(L11).

## 12. 알려진 한계 (기능)

- 대화 이력 전체를 매번 전송합니다(길이 제한·요약 없음).
- 응답 스트리밍이 없습니다. 프론트 채팅 타임아웃은 300초입니다.
- 표준 문서 검색은 단순 키워드 빈도 방식입니다(형태소 분석·벡터 검색 없음).
- PostgreSQL과 `GPT_BASE_URL`은 코드상 지원하지만 실제로 검증하지 않았습니다.
- `gpt-6-luna`는 도구를 쓸 때 추론(`reasoning_effort` low 이상)을 쓸 수 없습니다. Responses API로 옮겨야 합니다.

## 13. 확장 설계 방향

| 기능 | 설계 방향 |
|---|---|
| SSO | `get_current_user`에서 OIDC 토큰 검증 → `User` 조회·자동 생성(부서는 IdP 속성) |
| 데이터 플랫폼 | `knowledge.get_source()` 교체. 등급은 플랫폼 메타데이터 사용, 검색은 플랫폼 검색 API 사용 |
| 추론 + 도구 | `runtime.py`를 Responses API(`/v1/responses`)로 이전. 메시지 저장 형식도 함께 변경 |
| 스트리밍 | `POST /conversations/{id}/chat/stream` (SSE), 프론트 `st.write_stream` |
| 승인 단계 | `Tool`에 `requires_approval` 속성 → 런타임이 대기 상태를 반환하고 UI에서 승인 후 재개 |
| 감사 로그 외부 전송 | `audit.record()`에서 SIEM으로 동시 전송 |
