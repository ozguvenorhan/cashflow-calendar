from datetime import date

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import CurrentUser, current_user
from ..database import get_db
from ..models import DayNote
from ..schemas import DayNoteIn, DayNoteOut

router = APIRouter(prefix="/api/notes", tags=["notes"])


@router.get("", response_model=list[DayNoteOut])
def list_notes(
    start: date = Query(...),
    end: date = Query(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(current_user),
):
    stmt = (
        select(DayNote)
        .where(DayNote.user_id == user.id, DayNote.note_date >= start, DayNote.note_date <= end)
        .order_by(DayNote.note_date)
    )
    return db.scalars(stmt).all()


@router.put("/{note_date}", response_model=DayNoteOut | None)
def upsert_note(
    note_date: date,
    payload: DayNoteIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(current_user),
):
    """Create or replace the note for a day. An empty note deletes it."""
    note = db.get(DayNote, (user.id, note_date))
    if not payload.content.strip():
        if note is not None:
            db.delete(note)
            db.commit()
        return None
    if note is None:
        note = DayNote(user_id=user.id, note_date=note_date, content=payload.content)
        db.add(note)
    else:
        note.content = payload.content
    db.commit()
    db.refresh(note)
    return note


@router.delete("/{note_date}", status_code=status.HTTP_204_NO_CONTENT)
def delete_note(
    note_date: date, db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)
):
    note = db.get(DayNote, (user.id, note_date))
    if note is not None:
        db.delete(note)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
