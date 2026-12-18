from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..access import can_edit_flow, can_see_account, touches_common_account, visible_accounts, visible_flows
from ..auth import CurrentUser, current_user
from ..cashflow import compute_days
from ..database import get_db
from ..models import Account, CashFlow
from ..schemas import CashDayOut, CashFlowIn, CashFlowOut

router = APIRouter(prefix="/api", tags=["cash flow"])

MAX_RANGE_DAYS = 366 * 6


@router.get("/cashflow/days", response_model=list[CashDayOut])
def cash_days(
    start: date = Query(...),
    end: date = Query(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(current_user),
):
    """End-of-day balance per account and the flows occurring on each day of [start, end]."""
    if end < start or (end - start).days > MAX_RANGE_DAYS:
        raise HTTPException(status_code=400, detail="Invalid or too large date range")
    accounts = db.scalars(visible_accounts(user.id).order_by(Account.id)).all()
    flows = db.scalars(visible_flows(user.id).where(CashFlow.start_date <= end)).all()
    return compute_days(accounts, flows, start, end)


@router.get("/cash-flows", response_model=list[CashFlowOut])
def list_flows(db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)):
    return db.scalars(
        visible_flows(user.id).order_by(CashFlow.kind, CashFlow.start_date, CashFlow.id)
    ).all()


def _check_accounts(db: Session, payload: CashFlowIn, user_id: str) -> None:
    for account_id in (payload.account_id, payload.to_account_id):
        if account_id is None:
            continue
        account = db.get(Account, account_id)
        if not can_see_account(account, user_id):
            raise HTTPException(status_code=400, detail=f"Account {account_id} does not exist")
        # A transfer before either side exists would create or destroy money in the totals.
        if payload.kind == "transfer" and payload.start_date < account.opening_date:
            raise HTTPException(
                status_code=400,
                detail=f"A transfer can't start before '{account.name}' starts "
                f"({account.opening_date.isoformat()})",
            )


@router.post("/cash-flows", response_model=CashFlowOut, status_code=status.HTTP_201_CREATED)
def create_flow(
    payload: CashFlowIn, db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)
):
    _check_accounts(db, payload, user.id)
    flow = CashFlow(user_id=user.id, **payload.model_dump())
    db.add(flow)
    db.commit()
    db.refresh(flow)
    return flow


def _get_or_404(db: Session, flow_id: int, user_id: str) -> CashFlow:
    flow = db.get(CashFlow, flow_id)
    visible = flow is not None and (flow.user_id == user_id or touches_common_account(db, flow))
    if not visible:
        raise HTTPException(status_code=404, detail="Cash-flow item not found")
    if not can_edit_flow(db, flow, user_id):
        raise HTTPException(status_code=403, detail="This item involves another person's private account")
    return flow


@router.put("/cash-flows/{flow_id}", response_model=CashFlowOut)
def update_flow(
    flow_id: int,
    payload: CashFlowIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(current_user),
):
    flow = _get_or_404(db, flow_id, user.id)
    _check_accounts(db, payload, user.id)
    for key, value in payload.model_dump().items():
        setattr(flow, key, value)
    db.commit()
    db.refresh(flow)
    return flow


@router.delete("/cash-flows/{flow_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_flow(
    flow_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)
):
    db.delete(_get_or_404(db, flow_id, user.id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
