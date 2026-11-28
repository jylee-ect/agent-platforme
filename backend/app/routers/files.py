"""에이전트가 만든 파일(Word·Excel) 목록·내려받기. 만든 본인만 (관리자도 남의 파일은 404 — 대화 본문 비공개 원칙)."""
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..db import GeneratedFile, User, get_session
from ..files import MEDIA_TYPES, render
from ..scheduler import as_utc
from ..schemas import FileOut
from ..security import get_current_user

router = APIRouter(tags=["files"])


def file_out(f: GeneratedFile) -> dict:
    return {"id": f.id, "filename": f.filename, "kind": f.kind, "conversation_id": f.conversation_id,
            "orchestration_id": f.orchestration_id, "turn": f.turn,
            "created_local": as_utc(f.created_at).astimezone().strftime("%Y-%m-%d %H:%M")}


@router.get("/files", response_model=list[FileOut], summary="내가 만든 파일 목록 (대화·멀티 에이전트 작업으로 거르기)")
def list_files(conversation_id: int | None = None, orchestration_id: int | None = None,
               user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    stmt = select(GeneratedFile).where(GeneratedFile.user_id == user.id).order_by(GeneratedFile.id.desc()).limit(200)
    if conversation_id is not None:
        stmt = stmt.where(GeneratedFile.conversation_id == conversation_id)
    if orchestration_id is not None:
        stmt = stmt.where(GeneratedFile.orchestration_id == orchestration_id)
    return [file_out(f) for f in session.scalars(stmt)]


@router.get("/files/{file_id}", summary="파일 내려받기 (docx·xlsx). 저장된 내용으로 그때 만든다",
            responses={200: {"content": {MEDIA_TYPES["docx"]: {}, MEDIA_TYPES["xlsx"]: {}}}})
def download_file(file_id: int, user: User = Depends(get_current_user), session: Session = Depends(get_session)):
    f = session.get(GeneratedFile, file_id)
    if f is None or f.user_id != user.id:
        raise HTTPException(404, f"파일 {file_id} 를 찾을 수 없습니다")
    data = render(f.kind, f.spec)
    audit.record(session, user, "file.download", target_type="file", target_id=f.id,
                 detail={"kind": f.kind, "bytes": len(data)})
    return Response(data, media_type=MEDIA_TYPES[f.kind],
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(f.filename)}"})
