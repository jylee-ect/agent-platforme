r"""플랫폼의 모든 서비스를 한 번에 띄운다. Ctrl+C 로 모두 종료.

    .\.venv\Scripts\python.exe run_all.py                 (또는 run_all.cmd)
    .\.venv\Scripts\python.exe run_all.py --no-streamlit  (예전 Streamlit 화면은 빼고)
    .\.venv\Scripts\python.exe run_all.py --restart       (또는 restart.cmd: 떠 있는 것을 끄고 다시 띄운다)

- 이미 떠 있는 서비스(포트 사용 중)는 건너뛴다. --restart 를 주면 끄고 다시 띄운다.
- 모두 이 PC 에서만 접속된다(127.0.0.1).
- 백엔드는 자동 재시작 없이 뜬다. 백엔드 코드를 고쳤으면 Ctrl+C 후 다시 실행한다.
"""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
_venv = ROOT / ".venv" / "Scripts" / "python.exe"
PY = str(_venv) if _venv.exists() else sys.executable

# (이름, 포트, 작업 폴더, 명령, 열어 볼 주소)
SERVICES = [
    ("MOCK ITSM 티켓", 9201, ROOT, [PY, "mock_systems/itsm_mcp_server.py"], ""),
    ("MOCK 출입관리", 9202, ROOT, [PY, "mock_systems/access_control_api.py"], ""),
    ("MOCK 데이터 플랫폼", 9203, ROOT, [PY, "mock_systems/data_platform.py"], ""),
    ("백엔드 + 포털", 8000, ROOT / "backend",
     [PY, "-m", "uvicorn", "app.main:app", "--host", HOST, "--port", "8000"],
     f"http://{HOST}:8000/app/"),
    ("Streamlit 화면", 8501, ROOT / "frontend",
     [PY, "-m", "streamlit", "run", "app.py", "--server.address", HOST, "--server.port", "8501",
      "--server.headless", "true", "--browser.gatherUsageStats", "false"],
     f"http://{HOST}:8501/"),
]


def listening(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((HOST, port)) == 0


def port_owner(port: int) -> int | None:
    """그 포트에서 듣고 있는 프로세스 번호."""
    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, errors="replace").stdout
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0] == "TCP" and parts[1].endswith(f":{port}") and parts[2].endswith(":0"):
            return int(parts[-1])
    return None


def process_name(pid: int) -> str:
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True, errors="replace").stdout.strip()
    return out.split(",")[0].strip('"').lower() if out.startswith('"') else ""


def stop_existing(services) -> None:
    """포트를 잡고 있는 기존 서비스를 끈다. 파이썬 프로세스가 아니면 건드리지 않는다."""
    for name, port, *_ in services:
        pid = port_owner(port)
        if pid is None:
            continue
        owner = process_name(pid)
        if owner not in ("python.exe", "pythonw.exe", "streamlit.exe"):
            print(f"[그대로 둠] {port} 포트를 다른 프로그램({owner or pid})이 쓰고 있습니다. {name} 은(는) 띄우지 못합니다.")
            continue
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        deadline = time.time() + 10
        while listening(port) and time.time() < deadline:
            time.sleep(0.3)
        print(f"[끔]     {name} ({port}, 프로세스 {pid})" if not listening(port)
              else f"[못 끔]  {name} ({port}, 프로세스 {pid})")


def main() -> None:
    sys.stdout.reconfigure(line_buffering=True)  # 파일로 받을 때도 안내가 서비스 로그와 순서대로 나오게
    services =[s for s in SERVICES if not (s[1] == 8501 and "--no-streamlit" in sys.argv)]
    if not os.getenv("GPT_API"):
        print("[주의] 환경 변수 GPT_API 가 없습니다. 화면은 뜨지만 에이전트 실행은 실패합니다.")
    if not (ROOT / "web" / "dist" / "index.html").exists():
        print("[주의] 포털이 빌드되어 있지 않습니다(web\\dist 없음). build_web.ps1 을 먼저 실행하세요.")

    if "--restart" in sys.argv:
        stop_existing(services)

    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    # MOCK 커넥터가 쓰는 값 (실제 비밀값 아님). MOCK 시스템의 기본값과 같아야 하고, 없으면 출입관리·데이터 플랫폼 도구가 실패한다
    env.setdefault("MOCK_ACCESS_TOKEN", "mock-access-token")
    env.setdefault("MOCK_DP_IDENTITY_SECRET", "mock-identity-secret")
    started = []  # (이름, 포트, 프로세스)
    for name, port, cwd, cmd, _ in services:
        if listening(port):
            print(f"[건너뜀] {name} - {port} 포트에 이미 떠 있습니다.")
            continue
        started.append((name, port, subprocess.Popen(cmd, cwd=cwd, env=env)))
        print(f"[시작]   {name} ({port})")
    if not started:
        print("모든 서비스가 이미 떠 있습니다. 새로 띄운 것이 없어 끝냅니다.")
        return

    try:
        waiting = {port: name for name, port, _ in started}
        deadline = time.time() + 90
        while waiting and time.time() < deadline:
            for port in [p for p in waiting if listening(p)]:
                del waiting[port]
            if any(p.poll() is not None for _, _, p in started):
                break
            time.sleep(0.5)
        print()
        for name, port, _, _, url in services:
            state = "준비 안 됨" if port in waiting else "준비됨"
            print(f"  {state:<6} {name} ({port})  {url}")
        print("\n  Ctrl+C 를 누르면 여기서 띄운 서비스를 모두 끕니다.\n")

        while started:
            for item in list(started):
                if item[2].poll() is not None:
                    print(f"[꺼짐] {item[0]} (종료 코드 {item[2].returncode})")
                    started.remove(item)
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for _, _, p in started:
            if p.poll() is None:
                p.terminate()
        print("끝냈습니다.")


if __name__ == "__main__":
    main()
