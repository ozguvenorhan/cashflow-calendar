"""Move the data created before sign-in (user 'local') to a signed-in user.

    python -m app.assign_data <user id>            # dry run: shows what would move
    python -m app.assign_data <user id> --apply    # does it

Find your user id by opening http://localhost:4200 signed in, then /api/me (or the
Entra ID object id). Refuses to run if that user already has data of their own, so
nothing is ever overwritten.
"""

import argparse

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .database import LEGACY_USER, SessionLocal
from .models import Account, CashFlow, DayNote, Event

TABLES = (Event, DayNote, Account, CashFlow)


def _count(db: Session, model, user_id: str) -> int:
    return db.scalar(select(func.count()).select_from(model).where(model.user_id == user_id)) or 0


def assign_local_data(db: Session, target: str, apply: bool = False) -> dict[str, int]:
    """Re-own the local user's rows. Returns how many rows of each table move."""
    if target == LEGACY_USER:
        raise ValueError("Pick the signed-in user's id, not 'local'")

    # A new user's untouched starter account ('Budget', 0, unused) may be replaced.
    starter = None
    mine = db.scalars(select(Account).where(Account.user_id == target)).all()
    used = _count(db, CashFlow, target)
    if len(mine) == 1 and mine[0].name == "Budget" and not mine[0].opening_balance and not used:
        starter = mine[0]
    elif mine:
        raise ValueError(f"User {target} already has accounts; refusing to merge")
    for model in (Event, DayNote, CashFlow):
        if _count(db, model, target):
            raise ValueError(f"User {target} already has {model.__tablename__}; refusing to merge")

    moving = {m.__tablename__: _count(db, m, LEGACY_USER) for m in TABLES}
    if apply:
        if starter is not None:
            db.delete(starter)
            db.flush()
        for model in TABLES:
            db.execute(update(model).where(model.user_id == LEGACY_USER).values(user_id=target))
        db.commit()
    return moving


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("user_id")
    parser.add_argument("--apply", action="store_true", help="actually move the data")
    args = parser.parse_args()
    with SessionLocal() as db:
        moving = assign_local_data(db, args.user_id, apply=args.apply)
    verb = "Moved" if args.apply else "Would move"
    print(f"{verb} to {args.user_id}: " + ", ".join(f"{n} {t}" for t, n in moving.items()))
    if not args.apply:
        print("Run again with --apply to do it.")


if __name__ == "__main__":
    main()
