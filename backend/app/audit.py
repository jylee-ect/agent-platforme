from sqlalchemy.orm import Session

from .context import client_ip
from .db import AuditLog, User


def record(
    session: Session,
    user: User | None,
    action: str,
    *,
    target_type: str | None = None,
    target_id: object = None,
    outcome: str = "success",
    detail: dict | None = None,
    tokens: int | None = None,
    commit: bool = True,
) -> None:
    session.add(
        AuditLog(
            user_id=user.id if user else None,
            username=user.username if user else None,
            action=action,
            target_type=target_type,
            target_id=None if target_id is None else str(target_id),
            outcome=outcome,
            detail=detail,
            tokens=tokens,
            client_ip=client_ip.get(),
        )
    )
    if commit:
        session.commit()
