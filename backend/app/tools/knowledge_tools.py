"""회사 표준 문서 도구. 문서 열람 권한은 '대화를 요청한 사용자'의 clearance 로 판단한다."""
from .. import audit
from ..context import require_tool_context
from ..knowledge import DocAccessDenied, DocNotFound, get_source
from ..policy import CLEARANCE_LABELS
from .registry import tool


@tool(
    name="list_company_standards",
    description="회사 표준 문서(규정·정책·지침) 목록을 llms.txt 형식으로 반환한다. "
                "회사 규정이나 표준을 묻는 질문에는 먼저 이 목록을 확인하고, 필요한 문서를 read_company_standard 로 읽어라.",
    parameters={"type": "object", "properties": {}},
    risk="medium",
)
def list_company_standards() -> str:
    return get_source().index_text(require_tool_context().user)


@tool(
    name="search_company_standards",
    description="회사 표준 문서 본문을 키워드로 검색해 관련 문서 ID 와 발췌문을 반환한다.",
    parameters={
        "type": "object",
        "properties": {"query": {"type": "string", "description": "공백으로 구분한 검색어"}},
        "required": ["query"],
    },
    risk="medium",
)
def search_company_standards(query: str):
    results = get_source().search(query, require_tool_context().user)
    return results or "검색 결과가 없습니다. list_company_standards 로 전체 목록을 확인하세요."


@tool(
    name="read_company_standard",
    description="회사 표준 문서 1건의 본문을 반환한다. doc_id 는 목록에 표시된 ID (예: SEC-001).",
    parameters={
        "type": "object",
        "properties": {"doc_id": {"type": "string", "description": "문서 ID"}},
        "required": ["doc_id"],
    },
    risk="medium",
)
def read_company_standard(doc_id: str) -> str:
    ctx = require_tool_context()
    try:
        meta, body = get_source().get(doc_id, ctx.user)
    except DocNotFound:
        return f"ERROR: 문서 {doc_id} 를 찾을 수 없습니다. list_company_standards 로 ID 를 확인하세요."
    except DocAccessDenied as e:
        audit.record(ctx.session, ctx.user, "knowledge.read", target_type="document", target_id=e.doc.id,
                     outcome="denied", detail={"via": "tool", "agent_id": ctx.agent_id,
                                               "classification": e.doc.classification}, commit=False)
        return (f"ERROR: 접근 권한이 없습니다. 문서 {e.doc.id} 의 등급은 "
                f"{CLEARANCE_LABELS.get(e.doc.classification)} 입니다. 사용자에게 권한이 없다고 안내하세요.")
    audit.record(ctx.session, ctx.user, "knowledge.read", target_type="document", target_id=meta.id,
                 detail={"via": "tool", "agent_id": ctx.agent_id, "classification": meta.classification},
                 commit=False)
    return (f"[{meta.id}] {meta.title} (등급: {CLEARANCE_LABELS.get(meta.classification)}, "
            f"버전 {meta.version}, 개정 {meta.updated}, 담당 {meta.owner})\n\n{body}")
