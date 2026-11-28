r"""Claude Desktop 로컬 설정(claude_desktop_config.json)용 MCP 실행 파일 (stdio).

    "command": "<프로젝트>\.venv\Scripts\python.exe",
    "args": ["<프로젝트>\backend\mcp_stdio.py"],
    "env": {"AGENT_PLATFORM_API_KEY": "ap_..."}

작업 폴더(cwd)를 지정하지 않아도 되도록 이 파일 위치(backend)에서 app 패키지를 불러온다.
DB·GPT·커넥터 비밀값은 백엔드와 같은 환경변수(DATABASE_URL, GPT_API 등)를 쓴다. 자세한 내용은 docs/MCP_SERVER.md.
"""
import sys

from app.mcp_server import main

if __name__ == "__main__":
    if "--stdio" not in sys.argv:
        sys.argv.append("--stdio")
    main()
