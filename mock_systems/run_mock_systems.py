r"""MOCK 사내 시스템 3개를 함께 띄운다. Ctrl+C 로 모두 종료.

    .\.venv\Scripts\python.exe mock_systems\run_mock_systems.py

  ① ITSM 티켓 (MCP)         http://127.0.0.1:9201/mcp
  ② 출입관리 (REST API)      http://127.0.0.1:9202/openapi.json   (X-API-Token: MOCK_ACCESS_TOKEN, 기본 mock-access-token)
  ③ 데이터 플랫폼 (REST API)  http://127.0.0.1:9203/                (서비스 4종, 서명 비밀값: MOCK_DP_IDENTITY_SECRET,
                                                                     기본 mock-identity-secret)
처음 한 번은 setup_demo.py 로 커넥터·데모 에이전트를 등록한다.
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

procs = [subprocess.Popen([sys.executable, str(HERE / name)])
         for name in ("itsm_mcp_server.py", "access_control_api.py", "data_platform.py")]
print(__doc__)
try:
    for p in procs:
        p.wait()
except KeyboardInterrupt:
    pass
finally:
    for p in procs:
        p.terminate()
