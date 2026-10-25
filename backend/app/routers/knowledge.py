from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from .. import audit
from ..db import User, get_session
from ..knowledge import DocAccessDenied, DocNotFound, get_source
from ..policy import CLEARANCE_LABELS
from ..schemas import KnowledgeDoc, KnowledgeDocDetail, KnowledgeSearchHit
from ..security import get_current_user

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.get("/llms.txt", response_class=PlainTextResponse, summary="열람 가능한 표준 문서 인덱스 (llms.txt)")
def llms_txt(user: User = Depends(get_current_user)):
    return get_source().index_text(user)


@router.get("/docs", response_model=list[KnowledgeDoc])
def list_docs(user: User = Depends(get_current_user)):
    return [d.to_dict() for d in get_source().list_docs(user)]


@router.get("/search", response_model=list[KnowledgeSearchHit])
def search_docs(q: str = Query(min_length=1), user: User = Depends(get_current_user)):
    return get_source().search(q, user)


@router.get("/docs/{doc_id}", response_model=KnowledgeDocDetail)
def get_doc(doc_id: str, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    try:
        meta, body = get_source().get(doc_id, user)
    except DocNotFound:
        raise HTTPException(404, f"문서 {doc_id} 를 찾을 수 없습니다")
    except DocAccessDenied as e:
        audit.record(session, user, "knowledge.read", target_type="document", target_id=e.doc.id, outcome="denied",
                     detail={"via": "api", "classification": e.doc.classification})
        raise HTTPException(403, f"열람 권한이 없습니다 (문서 등급: {CLEARANCE_LABELS.get(e.doc.classification)})")
    audit.record(session, user, "knowledge.read", target_type="document", target_id=meta.id,
                 detail={"via": "api", "classification": meta.classification})
    return {**meta.to_dict(), "content": body}
