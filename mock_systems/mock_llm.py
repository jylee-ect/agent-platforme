r"""MOCK LLM: OpenAI 호환 Chat Completions 가짜 서버 (실제 GPT API 키 없이 플랫폼을 끝까지 시험하기 위함).

    .\.venv\Scripts\python.exe mock_systems\mock_llm.py   # http://127.0.0.1:9204/v1

    # 플랫폼(백엔드)을 이 서버에 붙이려면
    $env:GPT_BASE_URL = "http://127.0.0.1:9204/v1"; $env:GPT_API = "mock"

- 인증: Authorization 헤더는 무엇이든 받는다 (MOCK).
- POST /v1/chat/completions (stream / stream_options.include_usage / tools / tool_choice 지원), GET /v1/models
- 응답은 결정적이다. 마지막 사용자 메시지(u)와, 그 뒤에 도구 결과가 이미 있는지만 보고 정한다.
  1) tool_choice 가 select_agent 강제 → u 에 이름이 나온 후보(없으면 첫 후보)를 고른다
  2) 도구 결과가 아직 없고 도구가 주어졌으면 → call_agent / calculator / 워드·엑셀 / 현재 시각 / 문서 검색 순으로 1개 호출
  3) 그 밖에는 "MOCK 답변: ..." (도구 결과가 있으면 그 내용을 그대로 담는다 → 숫자 검증 가능)
- 포트: 환경변수 MOCK_LLM_PORT (기본 9204).
실제 모델이 아니며 답변 품질과 무관하다. 기능·흐름 시험용이다.
"""
import itertools
import json
import os
import re
import sys
import time
import uuid

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse

PORT = int(os.getenv("MOCK_LLM_PORT", "9204"))
MODELS = ["mock-gpt", "gpt-4o", "gpt-4o-mini", "gpt-5", "gpt-5-mini"]
_ids = itertools.count(1)

app = FastAPI(title="MOCK LLM (OpenAI 호환)", version="1.0")


# ---------- 메시지 해석 ----------
def text_of(content) -> str:
    """content 는 문자열 또는 [{type:text, text}] 목록일 수 있다."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return str(content)


def last_user(messages: list[dict]) -> tuple[str, list[str]]:
    """(마지막 user 메시지, 그 뒤에 나온 tool 메시지 내용들)"""
    idx = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
    u = text_of(messages[idx].get("content")) if idx >= 0 else ""
    results = [text_of(m.get("content")) for m in messages[idx + 1:] if m.get("role") == "tool"]
    return u, results


def tool_map(tools: list | None) -> dict[str, dict]:
    """이름 → function 정의"""
    out = {}
    for t in tools or []:
        fn = t.get("function") or {}
        if fn.get("name"):
            out[fn["name"]] = fn
    return out


CAND_RE = re.compile(r"^\s*-\s*agent_id=(\d+)\s*\|\s*([^|\n]+?)\s*\|", re.M)


def candidates(messages: list[dict]) -> list[tuple[int, str]]:
    """시스템·사용자 메시지의 '- agent_id=N | 이름 | ...' 줄에서 후보를 뽑는다."""
    found = []
    for m in messages:
        if m.get("role") in ("system", "user"):
            found += [(int(i), n) for i, n in CAND_RE.findall(text_of(m.get("content")))]
    return found


def enum_ids(fn: dict) -> list[int]:
    prop = ((fn.get("parameters") or {}).get("properties") or {}).get("agent_id") or {}
    return [v for v in prop.get("enum") or [] if isinstance(v, int) and v != 0]


def pick_agent(u: str, cands: list[tuple[int, str]], allowed: list[int]) -> int | None:
    """u 에 이름이 나온 후보 (긴 이름 우선). 후보 줄 자체는 비교에서 뺀다 (라우터는 후보를 u 에 넣어 보낸다)."""
    request = "\n".join(ln for ln in u.splitlines() if not ln.lstrip().startswith("- agent_id="))
    for aid, name in sorted(cands, key=lambda c: -len(c[1])):
        if (not allowed or aid in allowed) and name and name in request:
            return aid
    return allowed[0] if allowed else (cands[0][0] if cands else None)


# 수식 추출: 한글 연산어·기호를 바꾼 뒤 '수 연산자 수 ...' 를 찾는다
KO_OPS = [("곱하기", "*"), ("더하기", "+"), ("빼기", "-"), ("나누기", "/"), ("×", "*"), ("x", "*"), ("÷", "/")]
EXPR_RE = re.compile(r"\(?\s*\d+(?:\.\d+)?\s*\)?(?:\s*[-+*/]\s*\(?\s*\d+(?:\.\d+)?\s*\)?)+")


def find_expression(u: str) -> str | None:
    s = re.sub(r"(?<=\d),(?=\d{3})", "", u)
    for ko, op in KO_OPS:
        s = re.sub(rf"(?<=[\d\s)]){re.escape(ko)}(?=[\s\d(])", op, s) if ko == "x" else s.replace(ko, op)
    m = EXPR_RE.search(s)
    if not m:
        return None
    expr = re.sub(r"\s+", " ", m.group(0)).strip()
    return expr if expr.count("(") == expr.count(")") else re.sub(r"[()]", "", expr)


def has_any(u: str, words: tuple[str, ...]) -> bool:
    low = u.lower()
    return any(w in low for w in words)


def decide(body: dict) -> tuple[str | None, dict | None, str]:
    """(답변 텍스트, 도구 호출 {name, arguments}, 로그용 설명)"""
    messages = body.get("messages") or []
    tools = tool_map(body.get("tools"))
    u, results = last_user(messages)
    choice = body.get("tool_choice")
    forced = choice.get("function", {}).get("name") if isinstance(choice, dict) else None

    # 1) 라우터: select_agent 강제
    if forced == "select_agent":
        aid = pick_agent(u, candidates(messages), enum_ids(tools.get("select_agent", {})))
        args = {"agent_id": aid or 0, "confidence": 0.9, "reason": "MOCK 라우팅"}
        return None, {"name": "select_agent", "arguments": args}, f"select_agent agent_id={aid}"

    # 2) 도구 결과가 아직 없으면 도구 1개 호출
    if not results and tools and choice != "none":
        if "call_agent" in tools:
            aid = pick_agent(u, candidates(messages), enum_ids(tools["call_agent"]))
            return None, {"name": "call_agent", "arguments": {"agent_id": aid, "task": u}}, f"call_agent agent_id={aid}"
        expr = find_expression(u) if "calculator" in tools else None
        if expr:
            return None, {"name": "calculator", "arguments": {"expression": expr}}, f"calculator {expr}"
        if "create_word_document" in tools and has_any(u, ("워드", "word", "docx")):
            args = {"title": u[:30], "sections": [{"heading": "내용", "paragraphs": [u]}]}
            return None, {"name": "create_word_document", "arguments": args}, "create_word_document"
        if "create_excel_file" in tools and has_any(u, ("엑셀", "excel", "xlsx")):
            args = {"filename": "MOCK 표",
                    "sheets": [{"name": "Sheet1", "columns": ["항목", "값"], "rows": [["요청", u]]}]}
            return None, {"name": "create_excel_file", "arguments": args}, "create_excel_file"
        if "get_current_time" in tools and has_any(u, ("시각", "몇 시", "time")):
            return None, {"name": "get_current_time", "arguments": {}}, "get_current_time"
        search = next((n for n in tools if n.endswith("__search_documents")), None)
        if search and has_any(u, ("문서", "규정")):
            return None, {"name": search, "arguments": {"q": u}}, search

    # 3) 텍스트 답변
    if results:
        answer = "MOCK 답변: 도구 결과 " + " / ".join(r[:300] for r in results)
        return answer, None, f"answer (tool results {len(results)})"
    return "MOCK 답변: " + u, None, "answer"


# ---------- 응답 만들기 ----------
def usage_of(messages: list, out: str) -> dict:
    pt = max(1, len(json.dumps(messages, ensure_ascii=False)) // 4)
    ct = max(1, len(out) // 4)
    return {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}


def split3(text: str) -> list[str]:
    n = max(1, -(-len(text) // 3))
    return [text[i:i + n] for i in range(0, len(text), n)] or [""]


def sse(obj: dict) -> str:
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    body = await request.json()
    model = body.get("model") or "mock-gpt"
    answer, call, note = decide(body)
    tool_call = None
    if call:
        tool_call = {"id": f"call_mock_{next(_ids)}", "type": "function",
                     "function": {"name": call["name"], "arguments": json.dumps(call["arguments"], ensure_ascii=False)}}
    out = answer if answer is not None else tool_call["function"]["arguments"]
    usage = usage_of(body.get("messages") or [], out)
    stream = bool(body.get("stream"))
    print(f"[mock_llm] model={model} stream={stream} -> {note}", file=sys.stderr, flush=True)

    rid, created = f"chatcmpl-mock-{uuid.uuid4().hex[:12]}", int(time.time())
    finish = "tool_calls" if tool_call else "stop"
    if not stream:
        message = {"role": "assistant", "content": answer}
        if tool_call:
            message["tool_calls"] = [tool_call]
        return JSONResponse({"id": rid, "object": "chat.completion", "created": created, "model": model,
                             "choices": [{"index": 0, "message": message, "finish_reason": finish}], "usage": usage})

    include_usage = bool((body.get("stream_options") or {}).get("include_usage"))

    def chunk(delta: dict, finish_reason=None) -> str:
        return sse({"id": rid, "object": "chat.completion.chunk", "created": created, "model": model,
                    "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}]})

    def events():
        yield chunk({"role": "assistant", "content": ""})
        if tool_call:  # 도구 호출은 조각 1개로 (index 0)
            yield chunk({"tool_calls": [{"index": 0, **tool_call}]})
        else:
            for part in split3(answer):
                yield chunk({"content": part})
        yield chunk({}, finish)
        if include_usage:
            yield sse({"id": rid, "object": "chat.completion.chunk", "created": created, "model": model,
                       "choices": [], "usage": usage})
        yield "data: [DONE]\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@app.get("/v1/models")
def list_models():
    return {"object": "list", "data": [{"id": m, "object": "model", "created": 0, "owned_by": "mock"} for m in MODELS]}


@app.get("/", response_class=PlainTextResponse)
def help_text():
    return (f"MOCK LLM (OpenAI 호환) - 실제 모델이 아닙니다.\n"
            f"base_url = http://127.0.0.1:{PORT}/v1 , api_key = 아무 값\n"
            "POST /v1/chat/completions , GET /v1/models\n")


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT)
