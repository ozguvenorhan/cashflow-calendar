"""Who may see and change accounts and cash flows.

A common (shared) account belongs to everyone registered; a private one only to its creator.
A cash flow is visible to its creator and to anyone who can see an account it touches. It can
be changed by its creator, or by anyone if every account it touches is common.
"""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .models import Account, CashFlow


def visible_accounts(user_id: str):
    return select(Account).where(or_(Account.user_id == user_id, Account.shared.is_(True)))


def can_see_account(account: Account | None, user_id: str) -> bool:
    return account is not None and (account.shared or account.user_id == user_id)


def visible_flows(user_id: str):
    shared_ids = select(Account.id).where(Account.shared.is_(True))
    return select(CashFlow).where(
        or_(
            CashFlow.user_id == user_id,
            CashFlow.account_id.in_(shared_ids),
            CashFlow.to_account_id.in_(shared_ids),
        )
    )


def touches_common_account(db: Session, flow: CashFlow) -> bool:
    ids = [i for i in (flow.account_id, flow.to_account_id) if i is not None]
    return any((a := db.get(Account, i)) is not None and a.shared for i in ids)


def can_edit_flow(db: Session, flow: CashFlow, user_id: str) -> bool:
    if flow.user_id == user_id:
        return True
    ids = [i for i in (flow.account_id, flow.to_account_id) if i is not None]
    return all((a := db.get(Account, i)) is not None and a.shared for i in ids)
