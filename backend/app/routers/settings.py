from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..auth import CurrentUser, current_user
from ..database import get_db
from ..models import User
from ..schemas import SettingsIn, SettingsOut

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("", response_model=SettingsOut)
def get_settings(db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)):
    row = db.get(User, user.id)
    return SettingsOut(theme=row.theme or "auto")


@router.put("", response_model=SettingsOut)
def put_settings(
    payload: SettingsIn, db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)
):
    row = db.get(User, user.id)
    row.theme = payload.theme
    db.commit()
    return SettingsOut(theme=row.theme)
