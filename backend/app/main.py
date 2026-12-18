from contextlib import asynccontextmanager

from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .auth import CurrentUser, current_user
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import ensure_database, get_db
from .models import JobRun
from . import stocks_service
from .routers import accounts, cashflows, events, notes, stocks


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_database()
    # One background job keeps the latest stock prices fresh for everybody.
    stocks_service.quote_poller.start(settings.quote_interval_seconds)
    # And one hourly check that the daily price run happened; if the server was off, it catches up.
    stocks_service.daily_job.start(settings.daily_check_seconds)
    try:
        yield
    finally:
        stocks_service.daily_job.stop()
        stocks_service.quote_poller.stop()


app = FastAPI(title="Calendar API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list(),
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(events.router)
app.include_router(notes.router)
app.include_router(accounts.router)
app.include_router(cashflows.router)
app.include_router(stocks.router)


@app.get("/api/me")
def me(user: CurrentUser = Depends(current_user)):
    """Who the server thinks you are (handy when assigning old data to your account)."""
    return {"id": user.id, "name": user.name, "email": user.email, "auth_enabled": False}


@app.get("/api/jobs")
def jobs(db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)):
    """When the background jobs last ran (to see at a glance that prices are being kept fresh)."""
    return [
        {
            "name": j.name,
            "last_attempt_at": j.last_attempt_at,
            "last_success_at": j.last_success_at,
            "last_status": j.last_status,
        }
        for j in db.scalars(select(JobRun))
    ]


@app.get("/api/health")
def health():
    return {"status": "ok"}


# Desktop app: this same process serves the built Angular app, so there is one local address.
if settings.frontend_dir and (Path(settings.frontend_dir) / "index.html").is_file():
    _web = Path(settings.frontend_dir).resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def web(path: str):
        target = (_web / path).resolve()
        if path and target.is_file() and _web in target.parents:
            return FileResponse(target)
        return FileResponse(_web / "index.html")  # Angular's client-side routes
