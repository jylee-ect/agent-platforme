r"""관리 CLI (서버 없이 DB 에 직접 작업). backend 폴더에서 실행한다.

    ..\.venv\Scripts\python.exe -m app.manage list-users
    ..\.venv\Scripts\python.exe -m app.manage create-user kim --role builder --department 보안팀
    ..\.venv\Scripts\python.exe -m app.manage rotate-key admin      # 관리자 키 분실 시
"""
import argparse

from sqlalchemy import select

from . import audit
from .db import SessionLocal, User, init_db
from .governance_store import revoke_user_grants
from .security import generate_api_key, hash_api_key


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.manage")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list-users")
    p = sub.add_parser("create-user")
    p.add_argument("username")
    p.add_argument("--role", choices=["admin", "security", "builder", "user"], default="user")
    p.add_argument("--clearance", choices=["public", "internal", "confidential"], default="internal")
    p.add_argument("--department", default="")
    p.add_argument("--display-name", default="")
    p = sub.add_parser("rotate-key")
    p.add_argument("username")
    args = parser.parse_args()

    init_db()
    with SessionLocal() as session:
        if args.cmd == "list-users":
            for u in session.scalars(select(User).order_by(User.id)):
                print(f"{u.id:>3}  {u.username:<20} {u.role:<8} {u.clearance:<13} {u.department:<15} "
                      f"{'active' if u.is_active else 'INACTIVE'}")
            return

        if args.cmd == "create-user":
            key = generate_api_key()
            user = User(username=args.username, role=args.role, clearance=args.clearance,
                        department=args.department, display_name=args.display_name, api_key_hash=hash_api_key(key))
            session.add(user)
            session.flush()
            audit.record(session, None, "user.create", target_type="user", target_id=user.id,
                         detail={"username": user.username, "role": user.role, "via": "cli"})
        else:
            user = session.scalar(select(User).where(User.username == args.username))
            if user is None:
                raise SystemExit(f"사용자 {args.username} 이(가) 없습니다")
            key = generate_api_key()
            user.api_key_hash = hash_api_key(key)
            user.is_active = True
            revoke_user_grants(session, user.id)  # 옛 키로 받은 MCP 커넥터 토큰도 끊는다
            audit.record(session, None, "user.rotate_key", target_type="user", target_id=user.id,
                         detail={"via": "cli"})
        print(f"{user.username} 의 API 키 (다시 표시되지 않습니다):\n{key}")


if __name__ == "__main__":
    main()
