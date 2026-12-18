"""Manage who may sign in. Only accounts listed here can use the app.

    python -m app.users list
    python -m app.users add someone@example.com      # by email; bound to their account on first sign-in
    python -m app.users add <entra-object-id>        # by Entra ID object id
    python -m app.users remove someone@example.com   # or the object id; their data is kept

Changes take effect immediately, no restart needed.
"""

import argparse
import re

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .auth import LOCAL_USER_ID, PENDING_PREFIX, pending_id
from .database import SessionLocal
from .models import User

_GUID = re.compile(r"^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")


def _kind(identifier: str) -> str:
    return "id" if _GUID.match(identifier) else "email"


def _matches(identifier: str):
    ident = identifier.strip().lower()
    return or_(User.id == ident, func.lower(User.email) == ident)


def add_user(db: Session, identifier: str) -> str:
    ident = identifier.strip().lower()
    if not ident or (_kind(ident) == "email" and "@" not in ident):
        raise ValueError("Give an email address or an Entra ID object id")
    if db.scalars(select(User).where(_matches(ident))).first():
        return f"{ident} is already registered"
    if _kind(ident) == "id":
        db.add(User(id=ident, name="", email=""))
    else:
        db.add(User(id=pending_id(ident), name="", email=ident))
    db.commit()
    return f"Registered {ident}"


def remove_user(db: Session, identifier: str) -> str:
    rows = db.scalars(select(User).where(_matches(identifier))).all()
    rows = [r for r in rows if r.id != LOCAL_USER_ID]
    if not rows:
        return f"{identifier} is not registered"
    for row in rows:
        db.delete(row)
    db.commit()
    return f"Removed {identifier} (their plans, notes and money data are kept, not deleted)"


def list_users(db: Session) -> list[tuple[str, str, str]]:
    out = []
    for u in db.scalars(select(User).order_by(User.created_at, User.id)):
        state = "sign-in off" if u.id == LOCAL_USER_ID else "waiting for first sign-in" if u.id.startswith(PENDING_PREFIX) else "signed in"
        out.append((u.email or "(no email yet)", u.id if not u.id.startswith(PENDING_PREFIX) else "-", state))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("add").add_argument("who")
    sub.add_parser("remove").add_argument("who")
    args = parser.parse_args()
    with SessionLocal() as db:
        if args.cmd == "list":
            for email, uid, state in list_users(db):
                print(f"{email:40} {uid:38} {state}")
        elif args.cmd == "add":
            print(add_user(db, args.who))
        else:
            print(remove_user(db, args.who))


if __name__ == "__main__":
    main()
