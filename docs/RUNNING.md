# 실행·설정 안내

처음 띄우는 가장 짧은 순서는 [README](../README.md)에 있습니다. 이 문서는 그다음에 필요한 것들입니다: 따로 띄우기, 포털 빌드, 테스트, 환경변수.

> ⚠️ **테스트 모드**: 지금은 `AUTH_MODE=mock`이라 **비밀번호 없이 아무 사용자(관리자 포함)로 들어갈 수 있습니다.** `run_all.cmd`는 `127.0.0.1`(이 PC)에서만 열지만, `run_backend.ps1`·`run_frontend.ps1`은 `0.0.0.0`에서 대기하므로 이 스크립트로 띄울 때는 방화벽에서 8000·8501 포트를 사내망(또는 이 PC)으로 제한하세요. 전사 배포 전 과제는 [GOVERNANCE.md §7](GOVERNANCE.md)에 있습니다.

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

키를 바꾼 뒤에는 **새 터미널**에서 `restart.cmd` 로 다시 띄웁니다. 이미 열려 있던 터미널(VSCode 포함)과 거기서 띄운 서버는 예전 키를 갖고 있어 401(`expired_secret_key`)이 계속 납니다.

포털(React 화면)은 한 번 빌드해야 열립니다. Node.js 가 필요합니다 (5절).

```powershell
.\build_web.ps1
```

## 2. 한 번에 띄우기 (권장)

MOCK 시스템 3개, 백엔드(+포털), Streamlit 화면을 터미널 하나에서 띄웁니다. `Ctrl+C` 로 모두 꺼집니다.

```powershell
.\run_all.cmd                  # 또는 .\.venv\Scripts\python.exe run_all.py
.\run_all.cmd --no-streamlit   # 예전 Streamlit 화면은 빼고
.\restart.cmd                  # 떠 있는 것을 끄고 다시 띄움 (= run_all.py --restart)
```

- 포털 `http://127.0.0.1:8000/app/`, Streamlit `http://127.0.0.1:8501/`, API 문서(Swagger) `http://127.0.0.1:8000/docs`. 모두 이 PC 에서만 접속됩니다(127.0.0.1).
- `run_all.cmd` 는 이미 떠 있는 서비스(포트 사용 중)를 건너뜁니다. `restart.cmd` 는 그 포트를 잡고 있는 파이썬 프로세스를 끄고 다시 띄웁니다(다른 터미널이나 `run_backend.ps1` 로 띄운 것도 포함). 파이썬이 아닌 프로그램이 포트를 쓰고 있으면 건드리지 않습니다.
- 백엔드가 자동 재시작 없이 뜹니다. 백엔드 코드를 고쳤으면 `restart.cmd` 를 실행합니다.
- `.cmd` 라서 아래의 PowerShell 스크립트 실행 설정과 상관없이 실행됩니다.

처음 한 번, 그리고 MOCK 시스템의 코드나 기본 데이터가 바뀐 뒤에는 데모 커넥터와 데모 에이전트를 등록합니다. 서비스가 떠 있는 상태에서 실행합니다.

```powershell
.\.venv\Scripts\python.exe mock_systems\setup_demo.py
```

- 커넥터 7개(`access`, `itsm`, `dp_hr`, `dp_sales`, `dp_docs`, `dp_customers`, `dp_tables`)를 등록 요청하고 `admin2`가 승인합니다. 다시 실행하면 재동기화하고 바뀐 도구를 승인합니다.
- 데모 에이전트 7개를 만들고 MCP 공개까지 승인합니다. **이미 있는 에이전트는 고치지 않습니다.** 데모 에이전트의 프롬프트를 새로 받으려면 그 에이전트를 지우고 다시 실행합니다.

## 3. 따로 띄우기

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

### MOCK 시스템을 따로 띄울 때

`run_all.cmd` 는 MOCK 비밀값 2개를 알아서 넣습니다. 따로 띄울 때는 직접 넣습니다.

```powershell
# 터미널 3: MOCK 사내 시스템 3개 (ITSM 티켓 MCP :9201, 출입관리 REST API :9202, 데이터 플랫폼 :9203)
.\.venv\Scripts\python.exe mock_systems\run_mock_systems.py

# 백엔드는 MOCK 비밀값 2개를 환경변수로 넣고 실행
$env:MOCK_ACCESS_TOKEN = "mock-access-token"            # 출입관리 API 토큰
$env:MOCK_DP_IDENTITY_SECRET = "mock-identity-secret"   # 데이터 플랫폼 신원 서명 비밀값
.\run_backend.ps1
```

## 4. 커맨드 직접 입력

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

## 5. 포털 빌드 (React)

포털은 `web/` 에 있습니다. React 를 Node.js 로 **빌드**해 정적 파일(`web/dist`)을 만들고, 백엔드가 `/app/` 에서 함께 내줍니다. 운영에는 Node 서버가 필요 없습니다. `web/dist` 는 git 에 올리지 않으므로 새로 받은 PC 에서는 한 번 빌드해야 합니다. 포털 코드(`web/src`)를 고친 뒤에도 다시 빌드합니다.

```powershell
.\build_web.ps1        # 패키지 설치(npm ci) + 빌드 → web\dist
.\run_backend.ps1 -BindHost 127.0.0.1    # 다시 띄우면 http://127.0.0.1:8000/app/ 에서 포털이 열린다
.\run_web.ps1          # (개발용) http://localhost:5173/app/ — 코드를 고치면 바로 반영, API 는 :8000 으로 전달
```

> 스크립트 실행이 막히면(`이 시스템에서 스크립트를 실행할 수 없으므로…`) 3절의 `Set-ExecutionPolicy` 를 한 번 실행하거나, 설정을 바꾸지 않고 `powershell -ExecutionPolicy Bypass -File .\build_web.ps1` 처럼 실행합니다.

- npm 안전 수칙(`web/.npmrc`): 설치 스크립트 실행 안 함, 정확한 버전 고정, 나온 지 3일이 안 된 버전은 받지 않음. 설치는 `npm ci` 로만.

## 6. 테스트

```powershell
$env:PYTHONIOENCODING = "utf-8"                     # 한글 출력 깨짐 방지
.\.venv\Scripts\python.exe tests\unit_governance.py    # 거버넌스·커넥터·신원 토큰·웹훅 단위 (서버 불필요, GPT 호출 없음)
.\.venv\Scripts\python.exe tests\unit_dp_tables.py     # MOCK 데이터 플랫폼 범용 테이블: CSV·권한·읽기 전용 SQL (서버 불필요, GPT 호출 없음)
.\.venv\Scripts\python.exe tests\e2e_api.py            # API (백엔드 필요, GPT 약 25회 호출, 약 3~4분)
.\.venv\Scripts\python.exe tests\ui_smoke.py           # 화면 (백엔드 필요, GPT 약 5회 호출)
.\.venv\Scripts\python.exe tests\e2e_connectors.py     # 커넥터 (백엔드 + MOCK 시스템 필요)
.\.venv\Scripts\python.exe tests\e2e_data_platform.py  # 데이터 플랫폼 권한 시나리오 (백엔드 + MOCK 시스템)
.\.venv\Scripts\python.exe tests\e2e_webhooks.py       # 웹훅 (백엔드 필요)
.\.venv\Scripts\python.exe tests\e2e_multi_agent.py    # 멀티 에이전트 (백엔드 필요)
.\.venv\Scripts\python.exe tests\e2e_runtime.py        # 실행 추적·피드백·실행 전 승인·스트리밍·동시 위임 (백엔드 필요)
.\.venv\Scripts\python.exe tests\e2e_mcp.py            # MCP 서버: OAuth·API 키·stdio, 사용자별 권한 (MOCK LLM 으로도 가능, 8절)
.\.venv\Scripts\python.exe tests\e2e_portal.py          # 포털 API: 로그인 세션·같은 출처 검사·플레이그라운드
.\.venv\Scripts\python.exe tests\web_e2e.py             # 실제 브라우저(Edge)로 포털 화면 전체 흐름. 먼저 build_web.ps1
```

항목 수와 마지막 실행 결과는 [DEVELOPMENT_LOG.md §0](DEVELOPMENT_LOG.md)에 있습니다.

E2E·화면 테스트는 `AUTH_MODE=mock` 백엔드에서 테스트 사용자로 실행합니다. `zz_test_` 접두어 사용자·에이전트를 만들었다가 지우고, 바꾼 도구 권한·토큰 한도는 원래대로 되돌립니다.

테스트끼리 `zz_test_` 정리가 겹치므로 동시에 돌리지 말고 하나씩 실행합니다.

## 7. 환경변수

| 변수 | 기본값 | 설명 |
|---|---|---|
| `GPT_API` | (필수) | OpenAI API 키 |
| `GPT_MODEL` | `gpt-6-luna` | 에이전트를 만들 때 모델을 비워두면 쓰는 기본 모델 |
| `GPT_REASONING_EFFORT` | `none` | 에이전트를 만들 때 reasoning_effort를 생략하면 쓰는 값. 빈 문자열이면 보내지 않음 (아래 참고) |
| `GPT_BASE_URL` | - | Azure OpenAI, 사내 프록시 등 OpenAI 호환 엔드포인트 |
| `DATABASE_URL` | `sqlite:///backend/agent_platform.db` | PostgreSQL: `postgresql+psycopg://사용자:비밀번호@127.0.0.1:5432/DB이름` (비밀번호의 `@ : / # %`는 URL 인코딩) |
| `DB_AUTO_CREATE` | `true` | PostgreSQL DB가 없으면 시작 시 만듦 (계정에 CREATEDB 권한 필요). 운영에서는 `false`. 테이블은 항상 자동 생성 |
| `MAX_AGENT_STEPS` | `8` | 요청 1건당 최대 LLM↔도구 왕복 횟수 |
| `BACKEND_URL` | `http://127.0.0.1:8000` | 프론트엔드가 호출할 백엔드 주소 |
| `AUTH_MODE` | `mock` | `mock`: 테스트 사용자 선택(`X-User`) / `api_key`: `X-API-Key`만 허용 |
| `ADMIN_API_KEY` | - | (`api_key` 모드) 최초 관리자 키. 없으면 자동 생성해 `backend/initial_admin_key.txt`에 저장 |
| `PII_MASKING` | `true` | 주민등록번호·카드번호·휴대폰번호 자동 마스킹 |
| `DAILY_TOKEN_LIMIT` | `200000` | 일일 토큰 한도 **초기값** (최초 실행 시 DB로 복사, 이후 관리자 화면에서 변경). `0` = 제한 없음 |
| `DOCS_CONNECTOR` | `dp_docs` | 에이전트 문서 범위(컬렉션) 목록을 읽어 올 데이터 플랫폼 문서 커넥터 이름 |
| `DATA_PORTAL_URL` | `http://127.0.0.1:9203/portal` | (프론트) 문서 화면의 데이터 플랫폼 포털 링크 |
| `DATA_PLATFORM_URL` | `http://127.0.0.1:9203` | (프론트) 🧪 데이터 플랫폼 (MOCK) 시험 화면이 부르는 MOCK 데이터 플랫폼 주소 |
| `GPT_ROUTER_MODEL` | `GPT_MODEL`과 같음 | 자동 라우팅에서 에이전트를 고르는 모델 |
| `GPT_ROUTER_REASONING_EFFORT` | `GPT_REASONING_EFFORT`와 같음 | 라우터 모델의 reasoning_effort |
| `ROUTER_MAX_CANDIDATES` | `30` | 후보 에이전트가 이보다 많으면 키워드로 먼저 추림 |
| `SCHEDULER_ENABLED` | `true` | 백엔드 안 스케줄 실행기. **워커를 여러 개 띄우면 1곳에서만 켜세요** |
| `SCHEDULER_POLL_SECONDS` | `15` | 실행할 스케줄을 확인하는 주기(초) |
| `GPT_ORCH_MODEL` | `GPT_ROUTER_MODEL`과 같음 | 멀티 에이전트 오케스트레이터 모델 |
| `GPT_ORCH_REASONING_EFFORT` | 라우터 값과 같음 | 오케스트레이터 reasoning_effort (gpt-6-luna 는 `none`) |
| `ORCH_MAX_ROUNDS` | `6` | 요청 1건당 오케스트레이터 판단 횟수 상한 |
| `ORCH_MAX_DELEGATIONS` | `8` | 요청 1건당 에이전트 위임 횟수 상한 |
| `ORCH_MAX_PARALLEL` | `4` | 한 번에 맡긴 독립 작업을 동시에 실행할 최대 수 (SQLite 면 항상 1 = 순차) |
| `CONNECTOR_ALLOWED_HOSTS` | `127.0.0.1,localhost` | 커넥터 허용 주소 **초기값** (쉼표 구분, `*.example.com` = 하위 도메인). 이후 커넥터 화면에서 변경 |
| `MCP_ENABLED` | `true` | 에이전트를 MCP 서버(`/mcp`)로도 제공 ([MCP_SERVER.md](MCP_SERVER.md)) |
| `SESSION_TTL_HOURS` | `12` | 포털(웹 화면) 로그인 세션 유지 시간 |
| `SESSION_COOKIE_SECURE` | `false` | HTTPS 로 제공할 때 `true` (세션 쿠키 Secure 속성) |
| `PORTAL_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | 쿠키로 인증된 변경 요청을 받아 줄 출처 (개발 서버). 요청의 Host 와 같은 출처는 항상 허용 |
| `PLAYGROUND_MODEL` / `PLAYGROUND_REASONING_EFFORT` | 기본 모델 / `medium` | 플레이그라운드 대화형에서 AI 클라이언트 역할을 하는 모델과 추론 강도 |
| `MCP_PUBLIC_URL` | `http://127.0.0.1:8000` | 외부에서 접속하는 주소 (OAuth 발급자·리소스). 운영: `https://<도메인>` |
| `MCP_ALLOWED_HOSTS` / `MCP_ALLOWED_ORIGINS` | 공개 주소 호스트 + 로컬 / `https://claude.ai,https://claude.com` | Host·Origin 헤더 허용 목록 (DNS rebinding 방지) |
| `MCP_RATE_PER_MINUTE` / `MCP_MAX_CONCURRENT` / `MCP_MAX_CONCURRENT_PER_USER` | `20` / `8` / `2` | MCP 호출 수·동시 실행 제한 |
| `OAUTH_ACCESS_TTL` / `OAUTH_REFRESH_TTL` / `OAUTH_FAMILY_MAX` | `3600` / 30일 / 90일 | 커넥터 토큰 수명 (초) |
| `OAUTH_ALLOWED_REDIRECTS` / `OAUTH_REGISTER_PER_HOUR` | Claude 콜백 2개 / `60` | 등록 가능한 돌아갈 주소 (로컬 주소는 항상 허용), IP 당 시간당 등록 수 |
| `GPT_BASE_URL` (시험) | - | MOCK LLM 쓰려면 `http://127.0.0.1:9204/v1` (+ `GPT_API=mock`) |
| `WEBHOOK_MAX_BYTES` | `32768` | 웹훅 이벤트 본문 최대 크기 (넘으면 413) |
| `MOCK_ACCESS_TOKEN` | - | (MOCK) 출입관리 커넥터 비밀값. 백엔드·MOCK 시스템 모두 기본 `mock-access-token` |
| `MOCK_DP_IDENTITY_SECRET` | - | (MOCK) 데이터 플랫폼 커넥터의 요청자 신원 서명 비밀값. MOCK 데이터 플랫폼 기본값 `mock-identity-secret`과 같게 |

### 모델별 reasoning_effort 설정 (2026-10-24 실측)

| 모델 | 도구 사용 시 | 허용 값 |
|---|---|---|
| `gpt-6-luna` (기본) | **`none`이어야 함**. 다른 값이면 400 오류 | `none`, `low`, `medium`, `high`, `xhigh` (도구 없을 때) |
| `gpt-4.1`, `gpt-4o` 계열 | **보내지 않음**으로 설정. 값을 보내면 400 오류 | 지원 안 함 |

에이전트 관리 화면의 `reasoning_effort` 항목에서 에이전트마다 고를 수 있습니다.

## 8. GPT 키 없이 시험 (MOCK LLM)

평소에는 실제 `GPT_API` 키로 실행합니다. 키가 없는 환경에서 MCP 서버 연결만 확인할 때 쓰는 방법입니다.

```powershell
.\.venv\Scripts\python.exe mock_systems\mock_llm.py                     # :9204, OpenAI 호환 가짜 응답
$env:GPT_BASE_URL = "http://127.0.0.1:9204/v1"; $env:GPT_API = "mock"; .\run_backend.ps1
.\.venv\Scripts\python.exe tests\e2e_mcp.py
```

MOCK LLM 은 규칙대로만 답합니다(계산식이면 계산기, '워드'면 Word 파일 도구, 그 외 `MOCK 답변: ...`). 실제 GPT 로 돌아가려면 두 환경변수를 지우고 백엔드를 다시 띄웁니다.
