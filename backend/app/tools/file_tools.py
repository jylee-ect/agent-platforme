"""파일 만들기 도구: 사용자가 Word·Excel 파일을 원하면 답변 내용을 정리해 내려받을 수 있는 파일로 만든다.

- 모든 에이전트와 멀티 에이전트 오케스트레이터가 자동으로 쓸 수 있다 (에이전트에 따로 붙이지 않음, runtime.AUTO_TOOLS).
  관리자는 도구 권한에서 중지·역할 제한할 수 있다. 멀티 에이전트에서는 오케스트레이터만 만든다 (위임받은 에이전트 제외).
- 업무 데이터를 새로 가져오지 않는다. 대화에서 이미 얻은 내용을 파일 형태로 바꿀 뿐이다.
- 파일 내용(spec)만 저장하고 내려받을 때 만든다 (files.py). 만든 본인만 내려받는다.
"""
import json

from .. import audit
from ..context import require_tool_context
from ..db import GeneratedFile, OrchestrationStep
from ..files import render, safe_filename, validate
from .registry import tool

FILE_TOOLS = ("create_word_document", "create_excel_file")
RESULT_NOTE = ("파일을 만들었습니다. 화면에 다운로드 버튼이 표시됩니다. 답변에서는 파일 이름과 담긴 내용을 짧게 알리고, "
               "다운로드 링크·경로를 지어내지 마세요.")

_ROWS = {"type": "array", "items": {"type": "array", "items": {"type": ["string", "number", "boolean", "null"]}},
         "description": "행 목록. 각 행은 열 순서대로의 값 배열 (숫자는 숫자로)"}


def _save(kind: str, name: str, spec: dict) -> dict:
    ctx = require_tool_context()
    spec = validate(kind, spec)
    render(kind, spec)  # 지금 한 번 만들어 보아 내려받을 때 실패하지 않게 한다
    orchestration_id, turn = ctx.orchestration_id, ctx.turn
    if orchestration_id is None and ctx.conversation_id is not None:
        # 멀티 에이전트가 맡긴 작업 안에서 만든 경우에도 그 요청의 결과로 보이게 한다
        step = ctx.session.query(OrchestrationStep).filter_by(conversation_id=ctx.conversation_id).first()
        if step:
            orchestration_id, turn = step.orchestration_id, step.turn
    f = GeneratedFile(user_id=ctx.user.id, agent_id=ctx.agent_id, conversation_id=ctx.conversation_id,
                      orchestration_id=orchestration_id, turn=turn, kind=kind, filename=safe_filename(name, kind), spec=spec)
    ctx.session.add(f)
    ctx.session.flush()
    audit.record(ctx.session, ctx.user, "file.create", target_type="file", target_id=f.id, commit=False,
                 detail={"kind": kind, "agent_id": ctx.agent_id, "conversation_id": ctx.conversation_id,
                         "orchestration_id": orchestration_id})
    return {"file_id": f.id, "filename": f.filename, "kind": kind, "note": RESULT_NOTE}


@tool(
    name="create_word_document",
    description="사용자가 워드(Word·docx) 파일·문서·보고서로 달라고 할 때, 대화에서 정리한 내용을 내려받을 수 있는 Word 파일로 만든다. "
                "제목과 절(소제목·문단·글머리표·표)로 구성한다. 사용자가 요청에서 파일(워드·엑셀·docx·xlsx 등)을 명시적으로 원한 경우에만 쓴다. '정리해줘'·'요약해줘'만으로는 만들지 않는다.",
    parameters={
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "문서 제목"},
            "filename": {"type": "string", "description": "파일 이름 (확장자 없이, 생략하면 제목)"},
            "sections": {"type": "array", "description": "본문 절 목록 (순서대로)", "items": {
                "type": "object",
                "properties": {
                    "heading": {"type": "string", "description": "소제목 (없으면 빈 문자열)"},
                    "paragraphs": {"type": "array", "items": {"type": "string"}},
                    "bullets": {"type": "array", "items": {"type": "string"}, "description": "글머리표 항목"},
                    "table": {"type": "object", "properties": {"columns": {"type": "array", "items": {"type": "string"}},
                                                               "rows": _ROWS}},
                },
            }},
        },
        "required": ["title", "sections"],
    },
)
def create_word_document(title: str, sections: list, filename: str | None = None):
    return json.dumps(_save("docx", filename or title, {"title": title, "sections": sections}), ensure_ascii=False)


@tool(
    name="create_excel_file",
    description="사용자가 엑셀(Excel·xlsx) 파일·표로 달라고 할 때, 대화에서 정리한 표 데이터를 내려받을 수 있는 Excel 파일로 만든다. "
                "시트마다 열 이름과 행을 넣는다. 사용자가 요청에서 파일(워드·엑셀·docx·xlsx 등)을 명시적으로 원한 경우에만 쓴다. '정리해줘'·'요약해줘'만으로는 만들지 않는다.",
    parameters={
        "type": "object",
        "properties": {
            "filename": {"type": "string", "description": "파일 이름 (확장자 없이)"},
            "sheets": {"type": "array", "items": {
                "type": "object",
                "properties": {"name": {"type": "string", "description": "시트 이름 (31자 이하)"},
                               "columns": {"type": "array", "items": {"type": "string"}}, "rows": _ROWS},
                "required": ["name", "columns", "rows"],
            }},
        },
        "required": ["filename", "sheets"],
    },
)
def create_excel_file(filename: str, sheets: list):
    return json.dumps(_save("xlsx", filename, {"sheets": sheets}), ensure_ascii=False)
