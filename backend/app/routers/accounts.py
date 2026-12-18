from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..access import can_see_account, visible_accounts
from ..auth import CurrentUser, current_user
from ..database import get_db
from ..models import Account, CashFlow
from ..schemas import AccountIn, AccountOut

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


def _out(account: Account, user_id: str) -> AccountOut:
    out = AccountOut.model_validate(account)
    out.owned = account.user_id == user_id
    return out


@router.get("", response_model=list[AccountOut])
def list_accounts(db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)):
    accounts = db.scalars(visible_accounts(user.id).order_by(Account.id)).all()
    return [_out(a, user.id) for a in accounts]


@router.post("", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
def create_account(
    payload: AccountIn, db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)
):
    account = Account(user_id=user.id, **payload.model_dump())
    db.add(account)
    db.commit()
    db.refresh(account)
    return _out(account, user.id)


def _get_or_404(db: Session, account_id: int, user_id: str) -> Account:
    account = db.get(Account, account_id)
    if not can_see_account(account, user_id):
        raise HTTPException(status_code=404, detail="Account not found")
    return account


@router.put("/{account_id}", response_model=AccountOut)
def update_account(
    account_id: int,
    payload: AccountIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(current_user),
):
    account = _get_or_404(db, account_id, user.id)
    if payload.shared != account.shared:
        # Sharing exposes the account's flows to everyone, so only its creator may do it, and
        # it can't be undone: other people may already have added their own items to it.
        if account.shared:
            raise HTTPException(status_code=409, detail="A common account can't be made private again")
        if account.user_id != user.id:
            raise HTTPException(status_code=403, detail="Only the creator can share this account")
    for key, value in payload.model_dump().items():
        setattr(account, key, value)
    db.commit()
    db.refresh(account)
    return _out(account, user.id)


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    account_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)
):
    account = _get_or_404(db, account_id, user.id)
    used = db.scalar(
        select(func.count())
        .select_from(CashFlow)
        .where(or_(CashFlow.account_id == account_id, CashFlow.to_account_id == account_id))
    )
    if used:
        raise HTTPException(
            status_code=409,
            detail=f"'{account.name}' is used by {used} cash-flow item(s); change or delete them first",
        )
    if account.shared:
        # Everyone can see it, so deleting the last common account could leave people with none.
        remaining = db.scalar(select(func.count()).select_from(Account).where(Account.shared.is_(True)))
        if remaining <= 1:
            raise HTTPException(status_code=409, detail="There must be at least one common account")
    else:
        visible = visible_accounts(user.id).subquery()
        if db.scalar(select(func.count()).select_from(visible)) <= 1:
            raise HTTPException(status_code=409, detail="You need at least one account")
    db.delete(account)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
