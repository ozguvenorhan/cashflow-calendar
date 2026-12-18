"""Desktop edition: there is no sign-in. Everything belongs to one built-in user, 'desktop'."""

import threading
from dataclasses import dataclass
from datetime import date

from fastapi import Depends
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .database import get_db
from .models import Account, User

LOCAL_USER_ID = "desktop"
LOCAL_USER_NAME = "Desktop user"

_provisioned: set[str] = set()  # users whose starter account has been checked this run
_user_lock = threading.Lock()


@dataclass(frozen=True)
class CurrentUser:
    id: str
    name: str = ""
    email: str = ""


def _provision_account(db: Session, user_id: str) -> None:
    """Everyone starts with one account: the common Budget."""
    if not db.scalar(
        select(func.count())
        .select_from(Account)
        .where(or_(Account.user_id == user_id, Account.shared.is_(True)))
    ):
        db.add(Account(user_id=user_id, name="Budget", kind="budget", opening_date=date.today(), shared=True))


def current_user(db: Session = Depends(get_db)) -> CurrentUser:
    """The one built-in user, created on first use."""
    if LOCAL_USER_ID not in _provisioned:
        with _user_lock:
            if db.get(User, LOCAL_USER_ID) is None:
                db.add(User(id=LOCAL_USER_ID, name=LOCAL_USER_NAME))
            _provision_account(db, LOCAL_USER_ID)
            db.commit()
            _provisioned.add(LOCAL_USER_ID)
    return CurrentUser(LOCAL_USER_ID, LOCAL_USER_NAME)
