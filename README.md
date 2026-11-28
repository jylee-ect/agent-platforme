# Agent Platform

사내 업무용 AI 에이전트를 만들고, 사람마다 권한에 맞게 쓰게 하고, 운영을 통제하는 플랫폼입니다. 지금은 개발·시연 단계로, 사내 시스템과 데이터 플랫폼 자리에 MOCK 을 두고 실제 GPT 모델로 동작합니다.

## 핵심

1. **에이전트를 만들어 여러 방식으로 실행합니다.** 프롬프트와 도구를 골라 에이전트를 만들고, 채팅·멀티 에이전트·스케줄·웹훅으로 실행합니다.
2. **에이전트를 MCP 서버로 제공합니다.** 승인된 에이전트를 Claude 같은 AI 클라이언트에 커넥터로 연결해 씁니다. 포털의 플레이그라운드에서 같은 경로를 시험합니다.
3. **데이터는 데이터 플랫폼에서만 가져옵니다.** 플랫폼은 업무 데이터와 문서를 저장하지 않고, 데이터 권한도 판단하지 않습니다. 요청한 사람의 신원을 서명해 넘기면 데이터 플랫폼이 그 사람에게 허용된 것만 돌려줍니다. 그래서 같은 질문도 사람마다 답이 다릅니다.
4. **플랫폼은 기능과 운영을 통제합니다.** 도구 사용 권한, 커넥터 등록과 MCP 공개의 2인 승인, 데이터를 바꾸는 도구의 실행 전 승인, 토큰 한도, 감사 로그입니다.
5. **MOCK 데이터 플랫폼이 들어 있습니다.** 인사·영업·문서·고객 서비스와, CSV 로 아무 데이터나 넣고 SQL 로 조회하는 범용 테이블(인사 분석 예시 포함)로 실제 데이터 없이 전 과정을 시험합니다.

> ⚠️ 지금은 테스트 모드(`AUTH_MODE=mock`)라 **비밀번호 없이 아무 사용자(관리자 포함)로 들어갈 수 있습니다.** 아래 방법으로 띄우면 이 PC(`127.0.0.1`)에서만 접속됩니다.

## 실행

Python 3.12 와 Node.js(포털 빌드용)가 필요합니다. PowerShell 로 프로젝트 루트에서 실행합니다.

```powershell
# 1) 설치 (처음 한 번)
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
[Environment]::SetEnvironmentVariable("GPT_API", "sk-...", "User")   # OpenAI API 키. 등록한 뒤 새 터미널을 연다
.\build_web.ps1                                                       # 포털(React) 빌드

# 2) 띄우기: MOCK 시스템 3개 + 백엔드(포털 포함) + Streamlit. Ctrl+C 로 모두 끈다
.\run_all.cmd

# 3) 데모 등록 (처음 한 번, 다른 터미널에서): 커넥터 7개 + 데모 에이전트 7개
.\.venv\Scripts\python.exe mock_systems\setup_demo.py
```

| 주소 | 내용 |
|---|---|
| `http://127.0.0.1:8000/app/` | **포털**: 로그인(테스트 사용자 선택), 에이전트, 플레이그라운드, 데이터 플랫폼 (MOCK) |
| `http://127.0.0.1:8501/` | Streamlit 화면: 채팅, 멀티 에이전트, 스케줄, 웹훅, 커넥터, 관리자 |
| `http://127.0.0.1:8000/docs` | API 문서 (Swagger) |

- **다시 띄우기**: 코드를 고쳤거나 GPT 키를 바꿨으면 `.\restart.cmd` 를 실행합니다. 포털 코드(`web/`)를 고쳤으면 먼저 `.\build_web.ps1` 을 실행합니다.
- **처음 해 볼 것**: 포털에 `user_b`(인사 담당)로 로그인 → **플레이그라운드** → 예시 질문 **인사 데이터 분석**에서 하나를 실행합니다. 오른쪽 위에서 사용자를 `user_a2`(부서A 사원)로 바꿔 같은 질문을 하면 답의 범위가 달라집니다.

## 문서 안내

모든 문서는 [docs/](docs/) 에 있습니다. 처음이면 **사용 안내 → MOCK 데이터 플랫폼** 순서로, 코드를 고치려면 **개발 기록 → SDS** 순서로 읽습니다.

| 알고 싶은 것 | 문서 |
|---|---|
| 화면과 기능을 어떻게 쓰나. 테스트 사용자, 추천 시나리오, 커넥터·웹훅·멀티 에이전트, API 예시 | [사용 안내](docs/USER_GUIDE.md) |
| 어떤 예시 데이터가 있고 누구에게 무엇이 보이나. CSV 로 데이터 넣기, 인사 분석 예시 | [MOCK 데이터 플랫폼](docs/DATA_PLATFORM_MOCK.md) |
| 서비스를 따로 띄우기, 포털 빌드, 테스트, 환경변수 | [실행·설정 안내](docs/RUNNING.md) |
| 에이전트를 Claude Desktop·claude.ai·Claude Code 에 연결하기 | [MCP 서버](docs/MCP_SERVER.md) |
| 무엇을 만들어야 하나 (사양의 기준이 되는 사용 시나리오) | [사용 시나리오](docs/reference_usescenario.md) |
| 지금 구현이 시나리오와 어디가 다른가, 무엇이 결정됐나 | [시나리오 대비 차이](docs/SCENARIO_GAP.md) |
| 기능 요구사항과 구현 상태 | [SRS](docs/SRS.md) |
| 구조, DB, API 명세, 처리 흐름 | [SDS](docs/SDS.md) |
| 권한·보안 통제, 감사 로그, 전사 배포 전 과제 | [거버넌스](docs/GOVERNANCE.md) |
| 개발 이력, 코드 지도(무엇을 고치려면 어디를 보나), 겪은 함정, 백로그 | [개발 기록](docs/DEVELOPMENT_LOG.md) |
| 설계 배경 (인증·권한 구상, 프런트엔드 전환) | [AUTH_AND_PERMISSIONS.html](docs/AUTH_AND_PERMISSIONS.html), [FRONTEND_ARCHITECTURE.html](docs/FRONTEND_ARCHITECTURE.html) |
