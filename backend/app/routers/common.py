from fastapi import HTTPException
from sqlalchemy.orm import Session


def get_or_404(session: Session, model, obj_id: int):
    obj = session.get(model, obj_id)
    if obj is None:
        raise HTTPException(404, f"{model.__name__} {obj_id} 를 찾을 수 없습니다")
    return obj
