# 개발 기록 (바이브코딩용)

> **새 AI 코딩 세션을 시작할 때**: 이 파일, [README.md](../README.md), [SDS.md](SDS.md), [GOVERNANCE.md](GOVERNANCE.md)를 먼저 읽힌 뒤 작업을 지시하세요. 작업이 끝나면 이 파일의 §1 타임라인과 §7 백로그를 갱신하게 하세요.

---

## 0. 현재 상태 요약 (2026-10-25 기준, v0.4.0)

- **동작 기능**: 에이전트 제작·공유·사용, **자동 라우팅**(요청 → 알맞은 에이전트 선택·실행), **스케줄**(매일·주기·한 번, 자동 라우팅 가능), 회사 표준 문서(MOCK, llms.txt) 기반 답변, 에이전트 목록 API, **관리자 대시보드**.
- **거버넌스**: 테스트 사용자 4명 전환(mock 식별), 역할 3종, 공개 범위 + **개인 공유**, 문서 열람 등급, 도구별 사용 권한(역할·부서·중지) + **개인별 허용·차단**, 토큰 한도(전체·개별), 감사 로그, 개인정보 마스킹, SSRF 차단.
- **스택**: FastAPI + SQLAlchemy(SQLite) 백엔드, Streamlit 프론트엔드, OpenAI Chat Completions API(function calling).
- **표준 모델**: `gpt-6-luna` + `reasoning_effort=none` (도구를 쓰려면 필수). 라우터도 같은 모델.
- **테스트**: 단위 42 + API 82 + 화면 25 = 149개 항목 모두 통과.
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
| **SQLite** | 설치할 것이 없음. `DATABASE_URL`로 PostgreSQL 전환 가능 | 마이그레이션 도구(Alembic) 미도입. 스키마 변경 시 DB 파일 삭제 또는 Alembic 도입 필요 |
| **프론트는 백엔드 REST만 호출**(DB 직접 접근 없음) | 나중에 React 등으로 교체하거나 외부 시스템과 연동할 때 백엔드를 그대로 재사용 | — |
| **인증은 API 키(SHA-256 해시 저장)**, SSO는 나중에 | SSO 방식이 정해지지 않았음. `security.get_current_user`만 바꾸면 되도록 격리 | SSO 도입 시 이 함수만 교체 |
| **권한 판단은 `policy.py`에만** | 규칙이 흩어지면 누락이 생김. 라우터·도구는 policy 함수를 호출만 함 | 규칙 변경 시 policy + `tests/unit_governance.py` 수정 |
| **도구는 요청자 권한으로 실행** (`context.tool_context`) | 에이전트를 공유해도 요청자가 볼 수 없는 문서는 도구로도 못 보게 하기 위함 | 도구 함수 시그니처를 바꾸지 않으려고 contextvar 사용 |
| **볼 수 없는 리소스는 403 대신 404** | 존재 여부 자체를 숨김 | — |
| **감사 로그에 본문 미저장, FK 없음** | 개인정보 최소화. 사용자를 지워도 기록 유지 | 본문이 필요하면 별도 보관 정책 수립 후 추가 |
| **개인정보 마스킹은 저장·전송 전에** | 원본이 DB·외부 API 어디에도 남지 않게 함. 사용자 원문도 마스킹된 채 저장됨 | — |
| **표준 문서는 llms.txt + frontmatter, 호출마다 다시 읽음** | 파일만 고치면 즉시 반영. 데이터 플랫폼 전까지 단순하게 | `knowledge.get_source()` 교체로 데이터 플랫폼 전환 |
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
| **mock 식별(`X-User`) + 외부 연동 키 병행** | 사용자 요청(테스트에선 인증 불필요). SSO 교체 시 `get_current_user`만 변경. 외부 시스템 연동용 키는 운영에도 필요 | `AUTH_MODE=api_key`로 mock 비활성 |
| **기존 에이전트는 관리자 소유·public으로 이관** | 거버넌스 도입 전에는 모두가 쓸 수 있었으므로 동작을 유지 | — |

---

## 3. 코드 지도: 무엇을 고치려면 어디를 보나

| 하고 싶은 일 | 파일 |
|---|---|
| 새 도구 추가 | `backend/app/tools/` (새 파일이면 `tools/__init__.py`에 import 추가, `risk`와 기본 권한 `roles`·`departments` 지정) |
| 도구 권한 판단 규칙 변경 | `backend/app/policy.py` → `tool_denial_reason`, `can_attach_tool` |
| 도구 권한·토큰 한도 저장 방식 | `backend/app/governance_store.py` |
| 테스트 사용자·데모 에이전트 | `backend/app/security.py` → `PERSONAS`, `DEMO_AGENTS` (새 데모는 목록에 추가하면 다음 시작 때 1회 생성) |
| 라우팅 판단 방식(후보·프롬프트·모델) | `backend/app/orchestrator.py` → `router_candidates`, `ROUTER_PROMPT`, `choose_agent` |
| 스케줄 주기 종류·실행 방식 | `backend/app/scheduler.py` → `compute_next_run`, `run_schedule` |
| 개인별 권한 저장 | `backend/app/governance_store.py` → `user_overrides`, `set_user_override` |
| 대시보드 지표 추가 | 백엔드 `routers/governance.py` → `dashboard`, 화면 `frontend/views/dashboard.py` |
| 새 화면 추가 | `frontend/views/` 에 모듈 추가 → `app.py` import·reload 목록·메뉴에 등록 |
| 에이전트 실행 방식 변경(루프, 파라미터, 기록) | `backend/app/runtime.py` → `run_agent()` |
| API 엔드포인트 추가·변경 | `backend/app/routers/*.py` (새 라우터는 `main.py`에 등록), 요청·응답 형식은 `schemas.py` |
| 권한 규칙 변경 | `backend/app/policy.py` + `tests/unit_governance.py` |
| 인증 방식 변경(SSO) | `backend/app/security.py` → `get_current_user` |
| 마스킹 패턴 추가 | `backend/app/guardrails.py` → `PII_PATTERNS` |
| 감사 로그 항목 추가 | 해당 라우터·도구에서 `audit.record(...)` 호출 (도구·루프 안에서는 `commit=False`) |
| 표준 문서 추가·수정 | `backend/knowledge/standards/` (`.md` 추가 + `llms.txt`에 한 줄) |
| 데이터 플랫폼 연동 | `backend/app/knowledge.py` → `get_source()`가 새 소스 클래스를 반환하게 |
| DB 테이블·컬럼 변경 | `backend/app/db.py`. nullable 컬럼 추가는 재시작만 하면 자동 반영되고, 그 외 변경은 `backend/agent_platform.db` 삭제 후 재시작(데이터 삭제됨) |
| 환경변수·기본값 | `backend/app/config.py`, 프론트는 `frontend/api.py`의 `BACKEND_URL` |
| 화면 수정 | `frontend/app.py` (`login`, `page_chat`, `page_agents`, `agent_form`, `page_docs`, `page_admin` → `admin_users`·`admin_tool_policies`·`admin_token_limits`·`admin_audit`) |
| 백엔드 호출 함수 추가 | `frontend/api.py` |

---

## 4. 지켜야 할 규칙 (AI에게도 전달할 것)

1. **API 키는 `GPT_API` 환경변수에서만 읽습니다.** 코드, 문서, 로그에 키를 쓰지 않습니다.
2. **DB 메시지는 OpenAI 메시지 형식을 유지합니다.** `assistant`(tool_calls 포함) 다음에는 반드시 같은 `tool_call_id`를 가진 `tool` 메시지가 이어져야 합니다. 순서가 깨지면 다음 호출에서 OpenAI가 400을 반환합니다.
3. **도구 함수는 문자열이나 JSON 직렬화 가능한 값을 반환합니다.** 예외는 `Tool.run()`이 잡아 `ERROR:` 문자열로 바꿉니다.
4. **에이전트의 `tools`에는 레지스트리에 있는 이름만 허용합니다**(`routers/agents.check_tools`).
5. **프론트는 `frontend/api.py`를 통해서만 백엔드를 호출합니다.**
6. **기능을 바꾸면 `tests/`도 함께 갱신하고**, §5 검증 루틴을 통과시킵니다.
7. **문서 동기화**: API·DB·설정을 바꾸면 `docs/SDS.md`를, 요구사항 상태가 바뀌면 `docs/SRS.md`를, 통제 항목이 바뀌면 `docs/GOVERNANCE.md`를 갱신합니다.
8. **새 엔드포인트에는 반드시 인증 의존성**(`get_current_user` 또는 `require_roles`)을 붙입니다. 예외는 `/health`뿐입니다.
9. **권한 판단은 `policy.py` 함수로만 합니다.** 라우터에 `if user.role == ...`을 직접 쓰지 않습니다.
10. **사내 데이터를 다루는 도구는 `require_tool_context().user`로 권한을 확인**하고, 열람·거부를 `audit.record(..., commit=False)`로 남깁니다. 부서·역할 단위 제한은 도구 안에 쓰지 말고 `@tool(roles=..., departments=...)` 기본값과 관리자 정책으로 처리합니다.
11. **감사 로그와 응답에 원본 개인정보·API 키·대화 본문을 넣지 않습니다.**
12. **`backend/initial_admin_key.txt`, `*.db`는 커밋하지 않습니다**(`.gitignore`).

---

## 5. 검증 루틴 (완료 기준)

```powershell
# 1) 백엔드 실행 (별도 터미널)
.\run_backend.ps1
# 2) 테스트 (백엔드는 AUTH_MODE=mock, 기본값)
$env:PYTHONIOENCODING = "utf-8"
.\.venv\Scripts\python.exe tests\unit_governance.py   # 42개, 서버 불필요
.\.venv\Scripts\python.exe tests\e2e_api.py           # 82개 (약 3~4분)
.\.venv\Scripts\python.exe tests\ui_smoke.py          # 25개
# 3) 화면 확인
.\run_frontend.ps1   # http://127.0.0.1:8501
```

세 테스트가 모두 `PASS`이고 종료 코드가 0이면 완료로 봅니다. E2E·화면 테스트는 `zz_test_` 접두어 사용자·에이전트를 만들었다가 지우고, 바꾼 도구 권한·토큰 한도를 원복합니다.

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
| 화면에 `AttributeError: module 'api' has no attribute 'personas'` | 오래 떠 있던 Streamlit 프로세스는 `app.py`만 다시 실행하고, import한 `api.py`는 메모리의 옛 버전을 씀 | Streamlit 재시작. 재발 방지로 `app.py`에서 `api = importlib.reload(api)` |
| AppTest에서 radio·selectbox의 `.options`가 아이디가 아니라 표시 문구로 나옴 | `options`는 `format_func` 적용 결과 | 비교는 표시 문구로 하고, 선택은 `set_value(원래 값)`으로 |
| `try/except` 뒤의 `else:`를 `elif`로 바꾸면 SyntaxError | `try` 문의 `else`는 `if`의 else가 아님 | `else:` 블록 안에서 `if/else` 사용 |
| `python -I`로 실행한 스크립트에서 한글이 깨짐 | `-I`는 `PYTHONIOENCODING` 같은 환경변수도 무시함 | 한글 출력이 필요하면 `-I` 없이 실행 |
| OpenAI SDK가 예상보다 높은 3.x로 설치됨 | `openai>=1.50`으로 지정해 최신 버전이 설치됨 | `chat.completions` 인터페이스가 그대로 있는 것을 확인함. 재현성이 필요하면 `pip freeze > requirements.lock` 고려 |

---

## 7. 다음 작업 백로그 (우선순위순)

| 순위 | 작업 | 메모 |
|---|---|---|
| 0 | **전사 배포 P0** (법무·계약·보안 검토 포함) | [GOVERNANCE.md §7](GOVERNANCE.md) — 개발 외 항목이 대부분 |
| 1 | SSO + 조직도 연동 | `security.get_current_user` 교체, 부서는 IdP·HR 동기화. 방식 미정 (§8) |
| 2 | HTTPS + 네트워크 제한 (리버스 프록시, 백엔드 127.0.0.1) | GOVERNANCE L2·L3 |
| 3 | 대화 보관 기간 자동 삭제 | 기간 미정 (§8) |
| 4 | 데이터 플랫폼 연동 (`knowledge.get_source()` 교체) / 사내 시스템 도구 1호 | 대상 미정 |
| 5 | 스트리밍 응답 (SSE + `st.write_stream`) | |
| 6 | 대화 이력 길이 제한 / 요약 | 지금은 전체 이력을 매번 전송 |
| 7 | 에이전트·부서별 사용량 집계, 부서 예산 | 사용자별 집계는 완료 |
| 8 | 고위험 도구 승인 워크플로, 위험 도구 실행 전 사용자 확인 | SRS FR-16 |
| 9 | 개인정보 탐지 고도화 (이름·주소·계좌, 도구 결과에도 적용) | GOVERNANCE L5 |
| 10 | Alembic 마이그레이션, PostgreSQL, Docker 배포 | |
| 11 | 의존성 버전 고정 (`requirements.lock`) | |
| 12 | Responses API 전환 | gpt-6-luna에서 추론과 도구를 함께 쓰려면 필요 |
| 13 | 에이전트 변경 이력(시스템 프롬프트 diff), 전체 공개 심사 | GOVERNANCE D-1·D-2 |
| 15 | 라우팅 평가셋(대표 요청 → 기대 에이전트)과 정확도 측정 스크립트 | GOVERNANCE D-6, L13 |
| 16 | 스케줄 결과 알림(메일·메신저), 스케줄에서 허용할 도구 제한 | GOVERNANCE D-7, L14 |
| 17 | 여러 에이전트를 순서대로 잇는 다단계 작업(워크플로) | 현재 라우팅은 요청당 에이전트 1개 |
| 14 | 긴급 차단 범위 확대 (에이전트·사용자·전체) | 도구 단위는 완료 |
| ~~—~~ | ~~인증·권한, SSRF 차단, 토큰 사용량 저장~~ | Session 1 #6에서 완료 |
| ~~—~~ | ~~도구 역할·부서 권한, 관리자 토큰 한도 설정~~ | Session 1 #7에서 완료 |
| ~~—~~ | ~~자동 라우팅, 스케줄, 개인별 권한, 대시보드, 에이전트·부서별 사용량~~ | Session 2 #1에서 완료 |

## 8. 미결 사항

- 첫 연동 대상 사내 시스템과 업무, 데이터 플랫폼 일정
- SSO 방식 (OIDC / SAML)
- **대외비 데이터를 외부 LLM(OpenAI)으로 보내도 되는지** — GOVERNANCE §10-2
- 대화 보관 기간
- 사내망에서 OpenAI API로 직접 접속할 수 있는지, 아니면 Azure OpenAI·프록시를 거쳐야 하는지
- 운영 서버 위치와 접근 허용 범위

---

## 9. AI에게 작업을 맡길 때 쓰는 프롬프트 템플릿

```
docs/DEVELOPMENT_LOG.md, README.md, docs/SDS.md 를 먼저 읽어.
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
