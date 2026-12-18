import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import auth
from app.database import Base, get_db
from app.main import app


@pytest.fixture()
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    auth._provisioned.clear()
    yield TestClient(app)
    app.dependency_overrides.clear()
    auth._provisioned.clear()


def test_everything_belongs_to_the_desktop_user(client):
    me = client.get("/api/me").json()
    assert me["id"] == "desktop" and me["auth_enabled"] is False
    assert [a["name"] for a in client.get("/api/accounts").json()] == ["Budget"]


def test_no_token_needed(client):
    created = client.post(
        "/api/events", json={"title": "Dentist", "start_date": "2026-12-20", "end_date": "2026-12-20"}
    )
    assert created.status_code in (200, 201)
    assert [e["title"] for e in client.get("/api/events?start=2026-12-01&end=2026-12-31").json()] == ["Dentist"]


def test_nasdaq100_list_starts_from_the_built_in_one_when_nasdaq_is_down(monkeypatch):
    from sqlalchemy import func, select

    from app import stocks_service as svc
    from app.marketdata import MarketDataError
    from app.models import StockInfo

    class Down:
        def nasdaq100(self):
            raise MarketDataError("down")

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(svc, "_universe_checked", False)
    svc.set_market_client(Down())
    try:
        with sessionmaker(bind=engine)() as db:
            svc.ensure_universe(db)
            count = db.scalar(select(func.count()).select_from(StockInfo).where(StockInfo.is_nasdaq100.is_(True)))
    finally:
        svc.set_market_client(None)
    assert count > 90
    assert svc._universe_checked is False  # still retries NASDAQ later
