from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import CurrentUser, current_user
from ..database import get_db
from ..models import Event
from ..schemas import EventCreate, EventOut, EventUpdate

router = APIRouter(prefix="/api/events", tags=["events"])


@router.get("", response_model=list[EventOut])
def list_events(
    start: date = Query(..., description="First day of the visible range"),
    end: date = Query(..., description="Last day of the visible range"),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(current_user),
):
    """Return events that overlap the [start, end] range."""
    stmt = (
        select(Event)
        .where(Event.user_id == user.id, Event.start_date <= end, Event.end_date >= start)
        .order_by(Event.start_date, Event.all_day.desc(), Event.start_time, Event.id)
    )
    return db.scalars(stmt).all()


@router.post("", response_model=EventOut, status_code=status.HTTP_201_CREATED)
def create_event(
    payload: EventCreate, db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)
):
    event = Event(user_id=user.id, **payload.model_dump())
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


def _get_or_404(db: Session, event_id: int, user_id: str) -> Event:
    event = db.get(Event, event_id)
    # Other people's events look exactly like missing ones.
    if event is None or event.user_id != user_id:
        raise HTTPException(status_code=404, detail="Event not found")
    return event


@router.get("/{event_id}", response_model=EventOut)
def get_event(
    event_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)
):
    return _get_or_404(db, event_id, user.id)


@router.put("/{event_id}", response_model=EventOut)
def update_event(
    event_id: int,
    payload: EventUpdate,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(current_user),
):
    event = _get_or_404(db, event_id, user.id)
    for key, value in payload.model_dump().items():
        setattr(event, key, value)
    db.commit()
    db.refresh(event)
    return event


@router.delete("/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_event(
    event_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)
):
    db.delete(_get_or_404(db, event_id, user.id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
