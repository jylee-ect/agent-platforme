"""스트리밍 응답 (text/event-stream). 이벤트 1개 = 'data: {JSON}' 한 줄 + 빈 줄.

이벤트 종류는 runtime.agent_events / multi_agent.orchestrate_events 참고. 실행 중 오류는 HTTP 상태 대신
{"type": "error", "status": ..., "detail": ...} 이벤트로 알린다 (이미 200 응답을 보내기 시작했기 때문).
"""
import json
from collections.abc import Callable, Iterator

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from .db import SessionLocal


def _line(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


def stream_events(make_events: Callable[[Session], Iterator[dict]]) -> StreamingResponse:
    """make_events(session) 의 이벤트를 SSE 로 보낸다. 세션은 응답이 끝날 때까지 쓰도록 따로 연다.
    첫 이벤트(start)까지는 미리 실행해, 권한·한도 같은 시작 전 오류는 일반 HTTP 오류(403·409·429)로 돌려준다."""
    session = SessionLocal()
    try:
        events = make_events(session)
        first = next(events)
    except BaseException:
        session.close()
        raise

    def body():
        try:
            yield _line(first)
            for event in events:
                yield _line(event)
        except HTTPException as e:
            yield _line({"type": "error", "status": e.status_code, "detail": e.detail})
        except Exception as e:
            yield _line({"type": "error", "status": 502, "detail": f"{type(e).__name__}: {str(e)[:300]}"})
        finally:
            try:
                events.close()  # 연결이 끊겨 중간에 끝날 때는 여기서 실행 엔진의 정리(GeneratorExit)가 돈다
            finally:
                session.close()  # 정리 중 오류가 나도 세션(DB 연결·잠금)은 반드시 놓는다

    return StreamingResponse(body(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
