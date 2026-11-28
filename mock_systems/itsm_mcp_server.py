r"""MOCK 사내 시스템 ①: ITSM 티켓 시스템 (MCP 서버, Streamable HTTP).

    .\.venv\Scripts\python.exe mock_systems\itsm_mcp_server.py      # http://127.0.0.1:9201/mcp

실제 시스템이 아니며 커넥터 시연·테스트용 가짜 데이터를 돌려준다.
"""
import os

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

PORT = int(os.getenv("MOCK_ITSM_PORT", "9201"))

TICKETS = [
    {"ticket_id": "INC-1001", "title": "강남 사이트 출입통제기 통신 두절", "status": "open", "priority": "P2", "assignee": "운영1팀"},
    {"ticket_id": "INC-1002", "title": "관제 화면 지연 (5초 이상)", "status": "in_progress", "priority": "P3", "assignee": "관제시스템팀"},
    {"ticket_id": "INC-1003", "title": "판교 사이트 CCTV 3번 영상 끊김", "status": "open", "priority": "P2", "assignee": "운영2팀"},
    {"ticket_id": "REQ-2001", "title": "신규 입주사 출입카드 50매 발급 요청", "status": "open", "priority": "P4", "assignee": "출입관리팀"},
    {"ticket_id": "INC-0998", "title": "야간 화재 감지기 오작동", "status": "closed", "priority": "P1", "assignee": "운영1팀"},
]

server = MCPServer(
    name="itsm-mock",
    title="ITSM 티켓 시스템 (MOCK)",
    instructions="사내 IT 서비스 관리(ITSM) 티켓을 조회한다. 실제 시스템이 아닌 MOCK 데이터다.",
)


@server.tool(description="ITSM 티켓을 상태·키워드로 검색한다. status: open | in_progress | closed (생략 시 전체)",
             annotations=ToolAnnotations(read_only_hint=True))
def search_tickets(status: str | None = None, keyword: str | None = None) -> list[dict]:
    rows = [t for t in TICKETS if (not status or t["status"] == status) and (not keyword or keyword in t["title"])]
    return [{**t, "note": "MOCK 데이터"} for t in rows]


@server.tool(description="티켓 1건의 상세 정보를 조회한다.", annotations=ToolAnnotations(read_only_hint=True))
def get_ticket(ticket_id: str) -> dict:
    for t in TICKETS:
        if t["ticket_id"] == ticket_id:
            return {**t, "history": ["접수", "담당 배정"], "note": "MOCK 데이터"}
    raise ValueError(f"티켓 {ticket_id} 이(가) 없습니다")


if __name__ == "__main__":
    uvicorn.run(server.streamable_http_app(), host="127.0.0.1", port=PORT)
