# Agent Platform

GPT API 기반 에이전트 빌더 플랫폼입니다. 백엔드(FastAPI)가 에이전트 정의, 대화 저장, 실행을 맡고, Streamlit 화면에서 에이전트를 만들고 사용합니다.

- 화면: `http://<서버IP>:8501`
- API: `http://<서버IP>:8000` (Swagger 문서: `/docs`)
- 문서: [docs/](docs/) (개발 기록, SRS, SDS, 거버넌스)

> ⚠️ **주의 (테스트 모드)**: 지금은 `AUTH_MODE=mock`이라 **비밀번호 없이 아무 사용자(관리자 포함)로 들어갈 수 있습니다.** 백엔드와 프론트엔드는 `0.0.0.0`에서 대기하므로 방화벽에서 8000·8501 포트를 사내망(또는 이 PC)으로 제한하세요. 화면만 열려면 백엔드는 `127.0.0.1`로 띄우면 됩니다(아래 3번). 전사 배포 전 과제는 [docs/GOVERNANCE.md §7](docs/GOVERNANCE.md)에 있습니다.

## 0. 로그인 (테스트 사용자)

화면 왼쪽 **🔐 개발계 MOCK 로그인 — 권한 선택**에서 고르면 바로 그 사용자로 들어갑니다. 다른 권한을 고르면 즉시 전환됩니다. 모든 사용자는 서버의 공용 `GPT_API` 키로 AI를 씁니다.

> 화면에 `module 'api' has no attribute ...` 같은 오류가 나오면, 코드를 고치기 전부터 떠 있던 Streamlit을 재시작하세요(`Ctrl+C` 후 `.\run_frontend.ps1`).

| 아이디 | 표시 이름 | 역할 | 부서 | 시험 포인트 |
|---|---|---|---|---|
| `admin` | 관리자 | 관리자 | 플랫폼팀 | 관리자 메뉴(사용자·도구 권한·토큰 한도·사용량·감사 로그), 관리자 전용 도구 |
| `user_a` | 사용자 (부서A 제작자) | 제작자 | 부서A | 에이전트 만들기, 부서A 도구 부착 |
| `user_a2` | 같은 부서 사용자 | 사용자 | 부서A | 부서A 도구 사용 가능 |
| `user_b` | 다른 부서 사용자 | 사용자 | 부서B | 부서A 도구 **사용 불가** (에이전트는 보여도 도구가 빠짐) |

### 화면 구성

| 메뉴 | 대상 | 내용 |
|---|---|---|
| 🧭 **자동 라우팅** (첫 화면) | 전체 | 요청만 입력하면 **내가 쓸 수 있는 에이전트·도구** 중 알맞은 에이전트를 골라 실행. 선택 이유·확신도·후보 표시, 이어지는 질문은 같은 에이전트로 계속 |
| 채팅 | 전체 | 에이전트를 직접 골라 대화 |
| ⏰ **스케줄** | 전체 | 정해진 시각(매일·주기·한 번)에 요청 실행. 에이전트 지정 또는 자동 선택. 실행 이력·결과 |
| 에이전트 | 전체 (제작은 제작자 이상) | 만들기·수정, 공개 범위(개인·부서·전체) + **개인 공유** |
| 표준 문서 | 전체 | MOCK 표준 문서, llms.txt |
| 📊 **대시보드** | 관리자 | 오늘 지표, 일별 추이, 부서·에이전트·라우팅 분포, 권한 거부, 한도 근접 사용자, 최근 오류 |
| 관리자 | 관리자 | 사용자 / **개인별 권한**(도구 허용·차단, 개별 토큰 한도, 볼 수 있는 에이전트) / 도구 권한 / 토큰 한도 / 사용량 / 감사 로그 |

### 추천 시나리오

1. **자동 라우팅**: `user_a2`로 "오늘 관제 알람 현황 요약해줘" → 부서A 관제 도우미가 실행됩니다. 같은 요청을 `user_b`로 하면 권한이 없어 실행하지 않습니다. "보안사고 신고 기한은?"은 사내 규정 안내로 갑니다.
2. **개인별 권한**: `admin` → 관리자 → 개인별 권한 → `user_b`의 `get_security_alarm_summary`를 **허용** → `user_b`로 다시 요청하면 실행됩니다.
3. **스케줄**: `user_a2` → 스케줄 → "보안사고 신고 기한 알려줘", 에이전트 **자동 선택** → **지금 실행** → 실행 이력과 결과를 확인합니다.
4. **대시보드**: `admin` → 대시보드에서 위 활동이 집계된 것을 확인합니다.

- API로 호출할 때는 `X-User: user_a` 헤더를 붙입니다. Swagger(`/docs`)에서는 **Authorize → X-User**에 아이디를 넣습니다.
- 외부 시스템 연동용 키가 필요하면 관리자 → 사용자 → **외부 연동용 API 키 발급**을 쓰고 `X-API-Key` 헤더로 보냅니다.
- 운영 모드(`$env:AUTH_MODE = "api_key"`)에서는 `X-API-Key`만 허용합니다. 이때 최초 관리자 키는 `backend/initial_admin_key.txt`에 생성되고, 키를 잃어버리면 `cd backend; ..\.venv\Scripts\python.exe -m app.manage rotate-key admin`으로 재발급합니다.

---

## 1. 최초 설치 (1회)

PowerShell, 프로젝트 루트(`agent_platform/`)에서 실행합니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

API 키를 환경변수 `GPT_API`에 등록합니다. 이미 등록했다면 건너뛰세요.

```powershell
# 현재 터미널에만 적용
$env:GPT_API = "sk-..."
# 영구 적용 (새로 연 터미널부터 반영)
[Environment]::SetEnvironmentVariable("GPT_API", "sk-...", "User")
```

## 2. 실행: 스크립트 사용 (권장)

터미널 두 개를 열어 각각 실행합니다.

```powershell
.\run_backend.ps1      # 백엔드  0.0.0.0:8000 (코드를 수정하면 자동 재시작)
.\run_frontend.ps1     # 프론트  0.0.0.0:8501
```

호스트와 포트를 바꾸려면 인자를 넘깁니다.

```powershell
.\run_backend.ps1 -BindHost 127.0.0.1 -Port 9000
.\run_frontend.ps1 -Port 8600
```

> 스크립트 실행이 막히면(`이 시스템에서 스크립트를 실행할 수 없으므로…`) 다음을 한 번 실행합니다.
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

## 3. 실행: 커맨드 직접 입력

### PowerShell

가상환경을 켜면 `uvicorn`, `streamlit`을 바로 쓸 수 있습니다.

```powershell
.\.venv\Scripts\Activate.ps1          # 프롬프트 앞에 (.venv) 가 붙으면 성공
```

**백엔드 (터미널 1)**

```powershell
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

**프론트엔드 (터미널 2)**

```powershell
cd frontend
streamlit run app.py --server.address 0.0.0.0 --server.port 8501 --server.headless true
```

### 가상환경을 켜지 않고 실행 (프로젝트 루트에서)

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000 --reload
.\.venv\Scripts\python.exe -m streamlit run frontend\app.py --server.address 0.0.0.0 --server.port 8501 --server.headless true
```

### Git Bash / Linux / macOS

```bash
source .venv/Scripts/activate      # Linux·macOS: source .venv/bin/activate
export GPT_API="sk-..."

uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000 --reload
streamlit run frontend/app.py --server.address 0.0.0.0 --server.port 8501 --server.headless true
```

### 커맨드 주의사항

| 항목 | 설명 |
|---|---|
| Streamlit 실행 방식 | `python app.py`가 아니라 **`streamlit run app.py`**(또는 `python -m streamlit run app.py`)로 실행합니다. `python`으로 직접 실행하면 화면이 뜨지 않습니다. |
| uvicorn 앱 경로 | `app.main:app`은 `backend/` 기준 경로입니다. 루트에서 실행하면 `--app-dir backend`를 붙입니다. |
| `--reload` | 개발용입니다. 운영 환경에서는 빼고 `--workers 2`처럼 워커 수를 지정합니다. |
| `--server.headless true` | Streamlit 첫 실행 때 나오는 이메일 입력 프롬프트를 건너뛰고, 브라우저 자동 열기를 끕니다. |
| 백엔드만 내부에 두기 | 백엔드를 `--host 127.0.0.1`로 띄워도 같은 PC의 Streamlit은 정상 동작합니다. Streamlit이 서버 쪽에서 백엔드를 호출하기 때문입니다. |
| 프론트·백엔드를 다른 PC에 둘 때 | 프론트 실행 전에 `$env:BACKEND_URL = "http://<백엔드IP>:8000"`을 설정합니다. |
| Windows 방화벽 | 첫 실행 때 "Python 액세스 허용" 창이 뜨면, 사내망에서 접속하려면 **개인/도메인 네트워크**를 허용합니다. |

### 종료

각 터미널에서 `Ctrl + C`를 누릅니다. 포트가 계속 잡혀 있으면 다음으로 확인하고 정리합니다.

```powershell
Get-NetTCPConnection -LocalPort 8000,8501 -State Listen | Select-Object LocalPort, OwningProcess
Stop-Process -Id <OwningProcess>
```

## 4. 테스트

```powershell
$env:PYTHONIOENCODING = "utf-8"                     # 한글 출력 깨짐 방지
.\.venv\Scripts\python.exe tests\unit_governance.py  # 거버넌스 단위 42개 (서버 불필요, GPT 호출 없음)
.\.venv\Scripts\python.exe tests\e2e_api.py          # API 82개 (백엔드 필요, GPT 약 25회 호출, 약 3~4분)
.\.venv\Scripts\python.exe tests\ui_smoke.py         # 화면 25개 (백엔드 필요, GPT 약 3회 호출)
```

E2E·화면 테스트는 `AUTH_MODE=mock` 백엔드에서 테스트 사용자로 실행합니다. `zz_test_` 접두어 사용자·에이전트를 만들었다가 지우고, 바꾼 도구 권한·토큰 한도는 원래대로 되돌립니다.

## 5. 환경변수

| 변수 | 기본값 | 설명 |
|---|---|---|
| `GPT_API` | (필수) | OpenAI API 키 |
| `GPT_MODEL` | `gpt-6-luna` | 에이전트를 만들 때 모델을 비워두면 쓰는 기본 모델 |
| `GPT_REASONING_EFFORT` | `none` | 에이전트를 만들 때 reasoning_effort를 생략하면 쓰는 값. 빈 문자열이면 보내지 않음 (아래 참고) |
| `GPT_BASE_URL` | - | Azure OpenAI, 사내 프록시 등 OpenAI 호환 엔드포인트 |
| `DATABASE_URL` | `sqlite:///backend/agent_platform.db` | PostgreSQL 등으로 바꿀 수 있습니다 |
| `MAX_AGENT_STEPS` | `8` | 요청 1건당 최대 LLM↔도구 왕복 횟수 |
| `BACKEND_URL` | `http://127.0.0.1:8000` | 프론트엔드가 호출할 백엔드 주소 |
| `AUTH_MODE` | `mock` | `mock`: 테스트 사용자 선택(`X-User`) / `api_key`: `X-API-Key`만 허용 |
| `ADMIN_API_KEY` | - | (`api_key` 모드) 최초 관리자 키. 없으면 자동 생성해 `backend/initial_admin_key.txt`에 저장 |
| `PII_MASKING` | `true` | 주민등록번호·카드번호·휴대폰번호 자동 마스킹 |
| `DAILY_TOKEN_LIMIT` | `200000` | 일일 토큰 한도 **초기값** (최초 실행 시 DB로 복사, 이후 관리자 화면에서 변경). `0` = 제한 없음 |
| `KNOWLEDGE_DIR` | `backend/knowledge/standards` | 표준 문서 폴더 (`llms.txt` 위치) |
| `GPT_ROUTER_MODEL` | `GPT_MODEL`과 같음 | 자동 라우팅에서 에이전트를 고르는 모델 |
| `GPT_ROUTER_REASONING_EFFORT` | `GPT_REASONING_EFFORT`와 같음 | 라우터 모델의 reasoning_effort |
| `ROUTER_MAX_CANDIDATES` | `30` | 후보 에이전트가 이보다 많으면 키워드로 먼저 추림 |
| `SCHEDULER_ENABLED` | `true` | 백엔드 안 스케줄 실행기. **워커를 여러 개 띄우면 1곳에서만 켜세요** |
| `SCHEDULER_POLL_SECONDS` | `15` | 실행할 스케줄을 확인하는 주기(초) |

### 모델별 reasoning_effort 설정 (2026-10-24 실측)

| 모델 | 도구 사용 시 | 허용 값 |
|---|---|---|
| `gpt-6-luna` (기본) | **`none`이어야 함**. 다른 값이면 400 오류 | `none`, `low`, `medium`, `high`, `xhigh` (도구 없을 때) |
| `gpt-4.1`, `gpt-4o` 계열 | **보내지 않음**으로 설정. 값을 보내면 400 오류 | 지원 안 함 |

에이전트 관리 화면의 `reasoning_effort` 항목에서 에이전트마다 고를 수 있습니다.

## 6. 구조

```
agent_platform/
├─ backend/
│  ├─ app/
│  │  ├─ main.py        앱 생성, 라우터 등록, 접속 IP 기록 미들웨어
│  │  ├─ routers/       users · agents · conversations · routing · schedules · knowledge · governance API
│  │  ├─ runtime.py     에이전트 실행 루프 (토큰 한도 → 마스킹 → GPT ↔ 도구 → 감사 기록)
│  │  ├─ orchestrator.py 자동 라우팅 (요청자 권한 기준 후보 → 에이전트 선택 → 실행)
│  │  ├─ scheduler.py   스케줄 실행기 (백엔드 안 스레드, 소유자 권한으로 실행)
│  │  ├─ security.py    사용자 식별(mock·API 키), 역할 검사, 테스트 사용자·데모 에이전트 생성
│  │  ├─ policy.py      권한 정책 (공개 범위, 열람 등급, 도구 사용 권한)
│  │  ├─ governance_store.py  관리자가 바꾸는 설정 (도구 권한, 토큰 한도)
│  │  ├─ guardrails.py  개인정보 마스킹
│  │  ├─ audit.py       감사 로그 기록
│  │  ├─ knowledge.py   표준 문서 소스 (llms.txt, 데이터 플랫폼으로 교체 예정)
│  │  ├─ manage.py      관리 CLI (사용자 생성·키 재발급)
│  │  ├─ db.py · schemas.py · config.py · context.py
│  │  └─ tools/         도구 레지스트리, 기본 도구, 표준 문서 도구
│  └─ knowledge/standards/   llms.txt + MOCK 표준 문서 7종
├─ frontend/
│  ├─ app.py         Streamlit 진입점 (로그인, 메뉴, 채팅·에이전트·표준 문서·관리자 화면)
│  ├─ ui_common.py   공통 라벨·메시지 표시
│  ├─ views/         자동 라우팅 · 스케줄 · 대시보드 · 개인별 권한 화면
│  └─ api.py         백엔드 API 클라이언트
├─ tests/            단위·E2E·UI 테스트
├─ docs/             개발 기록, SRS, SDS, 거버넌스
├─ run_backend.ps1
└─ run_frontend.ps1
```

## 7. 에이전트 목록 API

외부 시스템이나 다른 화면에서 에이전트 목록을 가져올 때 씁니다. **요청한 사용자가 볼 수 있는 에이전트만** 반환합니다.

```powershell
$h = @{ "X-User" = "user_a" }      # mock 모드. 외부 연동 키는 @{ "X-API-Key" = "ap_..." }
Invoke-RestMethod http://127.0.0.1:8000/agents -Headers $h                       # 전체
Invoke-RestMethod "http://127.0.0.1:8000/agents?q=규정" -Headers $h               # 이름·설명 검색
Invoke-RestMethod "http://127.0.0.1:8000/agents?tool=read_company_standard" -Headers $h  # 특정 도구를 쓰는 에이전트
Invoke-RestMethod "http://127.0.0.1:8000/agents?mine=true" -Headers $h           # 내가 소유한 에이전트
```

```bash
curl -H "X-User: user_a" "http://127.0.0.1:8000/agents?q=관제"
```

응답 필드: `id, name, description, model, tools, visibility, shared_users, owner, can_edit, ...` (전체 명세는 [SDS §6](docs/SDS.md))

### 자동 라우팅·스케줄 API (외부 시스템 연동용)

```powershell
$h = @{ "X-User" = "user_a2"; "Content-Type" = "application/json" }
# 알맞은 에이전트를 골라 실행 (dry_run=true 면 고르기만)
Invoke-RestMethod http://127.0.0.1:8000/route -Method Post -Headers $h `
  -Body '{"message": "오늘 관제 알람 현황 요약해줘"}'
# 매일 09:00 자동 실행 (agent_id 생략 = 실행할 때마다 자동 라우팅)
Invoke-RestMethod http://127.0.0.1:8000/schedules -Method Post -Headers $h `
  -Body '{"name": "아침 관제 요약", "prompt": "오늘 관제 알람 현황 요약해줘", "schedule_type": "daily", "daily_time": "09:00"}'
```

> PowerShell 5.1에서 한글 본문이 깨지면 `-Body ([Text.Encoding]::UTF8.GetBytes('{...}'))`로 보내세요.

## 8. 회사 표준 문서 (MOCK, llms.txt)

데이터 플랫폼이 생기기 전까지 `backend/knowledge/standards/`의 **가상 표준 문서**를 사용합니다. 실제 회사 규정이 아닙니다.

- `llms.txt`가 인덱스입니다. 섹션(`##`)과 링크 목록(`- [제목](파일): 설명`)으로 구성됩니다.
- 각 문서의 frontmatter에 `classification`(public / internal / confidential)을 적습니다. 비어 있으면 대외비로 취급합니다.
- 사용자 열람 등급에 따라 목록과 본문 접근이 걸러집니다. 화면의 **표준 문서** 메뉴와 API `GET /knowledge/llms.txt`, `/knowledge/docs`, `/knowledge/search`로 볼 수 있습니다.
- 에이전트에서 쓰려면 도구 `list_company_standards`, `search_company_standards`, `read_company_standard`를 붙입니다.
- **문서 추가**: 같은 폴더에 `.md` 파일을 만들고 `llms.txt`에 한 줄을 추가합니다. 재시작하지 않아도 바로 반영됩니다.

## 9. 도구 추가하기

`backend/app/tools/` 아래에 함수를 만들고 `@tool` 데코레이터를 붙입니다. 새 파일을 만들었다면 `tools/__init__.py`에서 import 해야 등록됩니다.

- `risk`(위험 등급 라벨)와 **기본 사용 권한** `roles`·`departments`를 지정합니다. 지정하지 않으면 모든 사용자가 쓸 수 있습니다.
- 기본 권한은 처음 등록될 때 DB로 복사됩니다. 이후에는 **관리자 → 도구 권한**에서 바꿉니다.
- 권한은 대화를 요청한 사용자 기준으로 판단합니다. 권한이 없으면 그 도구는 모델에게 제공되지 않습니다.

```python
from ..context import require_tool_context
from .registry import tool

@tool(
    name="search_alarm_logs",
    description="날짜별 보안 알람 로그를 조회한다.",
    parameters={
        "type": "object",
        "properties": {"date": {"type": "string", "description": "YYYY-MM-DD"}},
        "required": ["date"],
    },
    risk="medium",  # low: 내부 데이터 없음 / medium: 사내 데이터 조회 / high: 외부 네트워크·데이터 변경
    departments=("부서A",),  # 기본 허용 부서 (roles=("admin",) 처럼 역할로도 제한 가능)
)
def search_alarm_logs(date: str):
    user = require_tool_context().user  # 요청한 사용자 (권한 판단에 사용)
    ...  # 사내 API / DB 조회
```

API 전체 명세는 [docs/SDS.md](docs/SDS.md)에 있습니다.
