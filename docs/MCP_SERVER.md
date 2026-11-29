# MCP 서버: Claude Desktop·claude.ai·Claude Code 에서 에이전트 쓰기

플랫폼의 에이전트를 **MCP 서버**로도 제공합니다. 백엔드가 뜨면 `http://127.0.0.1:8000/mcp`(Streamable HTTP)에 함께 뜹니다.

| 도구 | 하는 일 |
|---|---|
| `list_agents` | 연결한 사용자가 쓸 수 있는 에이전트와, 그 사람 권한으로 쓸 수 있는/없는 도구 (읽기 전용) |
| `ask_agent` | 에이전트 1개에게 질문. 결과의 `conversation_id`를 넘기면 이어서 묻기. 대화는 플랫폼에 `source=mcp`로 남음 |
| `ask_multi_agent` | 멀티 에이전트(여러 에이전트에게 나눠 맡기고 종합). `orchestration_id`로 이어서 묻기 |

- **모든 실행은 연결한 사용자의 권한**입니다. 에이전트 공개 범위, 도구 권한, 토큰 한도, 데이터 플랫폼 권한, 감사 로그가 화면에서 쓸 때와 같습니다.
- **데이터를 바꾸는 도구(실행 전 승인 필요)는 MCP 에서 실행하지 않습니다.** 승인은 사람이 포털의 에이전트 채팅 화면에서 합니다. Claude 쪽의 '도구 허용' 확인은 AI 클라이언트의 장치라 플랫폼 승인을 대신할 수 없기 때문입니다.
- 사용자별 분당 호출 수(`MCP_RATE_PER_MINUTE`, 기본 20)와 동시 실행 수(사용자 2, 전체 8) 제한, 감사 로그 `mcp.call`·`oauth.*`. 만든 Word·Excel 파일은 파일 이름만 알려 주고, 내려받기는 포털의 에이전트 채팅·멀티 에이전트 화면에서 합니다.
- **OAuth 보안**: 돌아갈 주소는 허용 목록만 등록(Claude 콜백 `https://claude.ai/api/mcp/auth_callback`·`https://claude.com/...`, 로컬 `http://127.0.0.1·localhost`), 인가 코드·refresh 는 한 번만 교환되고 다시 오면 그 로그인의 토큰 전부 폐기, refresh 로 이어 쓰기는 로그인 후 최대 90일. **사용자 비활성화·삭제·API 키 재발급 시 그 사람의 커넥터 토큰도 즉시 폐기**됩니다.

### 인증

| 방식 | 쓰는 곳 | 사용자 식별 |
|---|---|---|
| **OAuth 2.1** (플랫폼 내장 인가 서버: 동적 등록·PKCE·refresh 교체) | claude.ai·Claude Desktop **커스텀 커넥터**, Claude Code | 연결할 때 뜨는 **플랫폼 로그인·동의 화면**. 개발계(mock + 로컬 주소)는 사용자 선택, 그 외에는 **플랫폼 API 키** 입력 (SSO 도입 시 회사 로그인으로 교체) |
| **플랫폼 API 키를 Bearer 로** (`Authorization: Bearer ap_...`) | Claude Code `--header`, 스크립트, 브리지 | 키 주인 (관리자 → 사용자 → **외부 연동용 API 키 발급**) |
| **stdio** (로컬 프로세스) | Claude Desktop 로컬 설정 | 환경변수 `AGENT_PLATFORM_API_KEY` 의 키 주인 |

### A. 지금 이 PC 의 Claude Desktop (로컬 설정, stdio)

`%APPDATA%\Claude\claude_desktop_config.json` (Claude Desktop → 설정 → 개발자 → 구성 편집):

```json
{
  "mcpServers": {
    "agent-platform": {
      "command": "D:\\20250515_backup\\work\\에스원_업무\\agent_platform\\.venv\\Scripts\\python.exe",
      "args": ["D:\\20250515_backup\\work\\에스원_업무\\agent_platform\\backend\\mcp_stdio.py"],
      "env": { "AGENT_PLATFORM_API_KEY": "ap_..." }
    }
  }
}
```

- 이 방식은 Claude Desktop 이 이 PC 에서 플랫폼 코드를 직접 실행합니다. 백엔드와 같은 환경변수(`DATABASE_URL`, `GPT_API`, 커넥터 비밀값 `MOCK_ACCESS_TOKEN`·`MOCK_DP_IDENTITY_SECRET` 등)가 필요합니다. 사용자 환경변수로 등록돼 있으면 그대로 쓰고, 아니면 위 `env` 에 함께 넣습니다.
- 저장 후 Claude Desktop 을 완전히 종료했다 다시 켜면 도구 3개가 보입니다.

### B. Claude Code

```powershell
# API 키로 (가장 간단)
claude mcp add --transport http agent-platform http://127.0.0.1:8000/mcp --header "Authorization: Bearer ap_..."
# 또는 OAuth: 헤더 없이 추가하고 /mcp 에서 인증 → 브라우저에 플랫폼 로그인·동의 화면
claude mcp add --transport http agent-platform http://127.0.0.1:8000/mcp
```

### C. (나중에) 별도 서버에 띄워 claude.ai·Claude Desktop **커스텀 커넥터**로 연결

커스텀 커넥터는 사용자 PC 가 아니라 **Anthropic 클라우드에서** 서버로 접속합니다. 그래서 아래가 필요합니다.

1. **공인 HTTPS 도메인, 443 포트** (다른 포트 불가), 공인 DNS **A 레코드(IPv4)**, 사설 IP 로 해석되면 안 됨, 다른 호스트로 리다이렉트 금지.
2. **방화벽**: Anthropic 접속 대역 `160.79.104.0/21`(및 `153.61.208.0/20`) 허용. 사내망에만 둘 경우 Enterprise 의 MCP tunnels(미리보기) 검토.
3. **환경변수**:
   - `MCP_PUBLIC_URL=https://<도메인>` (OAuth 발급자·리소스 주소. 커넥터에 넣는 주소 `https://<도메인>/mcp` 와 정확히 같아야 함)
   - `AUTH_MODE=api_key` (또는 SSO 도입 후). mock 모드에서 `MCP_PUBLIC_URL` 이 로컬 주소가 아니면 **MCP 서버가 켜지지 않습니다**(누구나 행세 가능한 상태로 외부에 열리는 것 방지). 로컬이 아닌 `http://` 주소도 켜지지 않습니다(OAuth 는 https 필수). 백엔드 로그에 이유가 남습니다.
   - 필요 시 `MCP_ALLOWED_HOSTS`(리버스 프록시가 전달하는 Host), `MCP_ALLOWED_ORIGINS`.
4. **리버스 프록시**(nginx 등): `https://<도메인>` → 백엔드, `Host` 헤더 그대로 전달, 응답 버퍼링 끄기(SSE).
5. **연결**: claude.ai → 설정 → 커넥터 → **커스텀 커넥터 추가** → URL `https://<도메인>/mcp`, 인증은 **자동 등록(DCR)** → 연결하면 플랫폼 로그인·동의 화면 → API 키 입력 → 허용. Team·Enterprise 는 조직 Owner 가 추가하고 구성원이 각자 연결합니다. 추가한 뒤 인증 설정은 바꿀 수 없어 삭제 후 다시 추가해야 합니다.
6. 도구 호출 제한 시간은 약 240초입니다. 멀티 에이전트처럼 오래 걸리는 요청은 그 안에 끝나야 합니다.

GPT 키 없이 MCP 연결만 시험하는 방법(MOCK LLM)은 [RUNNING.md](RUNNING.md) 8절에 있습니다. 포털의 **플레이그라운드**는 같은 MCP 경로를 화면에서 시험합니다 ([USER_GUIDE.md](USER_GUIDE.md) 2절).
