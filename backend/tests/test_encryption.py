"""Money values are encrypted in the database and read back unchanged."""

from datetime import date
from decimal import Decimal

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import crypto
from app.config import settings
from app.database import Base, encrypt_existing_values
from app.models import Account, CashFlow


@pytest.fixture()
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(settings, "data_encryption_key", Fernet.generate_key().decode())
    yield engine, sessionmaker(bind=engine, expire_on_commit=False)


def _raw(engine, sql):
    with engine.connect() as conn:
        return [row[0] for row in conn.execute(text(sql))]


def test_amounts_are_unreadable_in_sql_but_round_trip(db):
    engine, factory = db
    with factory() as s:
        s.add(Account(id=1, user_id="u", name="Budget", opening_balance=Decimal("1234.50"), opening_date=date(2026, 1, 1)))
        s.add(CashFlow(user_id="u", name="Rent", kind="expense", amount=Decimal("950.25"), account_id=1, start_date=date(2026, 1, 1)))
        s.commit()
    raw = _raw(engine, "SELECT amount FROM cash_flows") + _raw(engine, "SELECT opening_balance FROM accounts")
    assert all(v.startswith("enc1:") and "950" not in v and "1234" not in v for v in raw)
    with factory() as s:
        assert s.query(CashFlow).one().amount == Decimal("950.25")
        assert s.query(Account).one().opening_balance == Decimal("1234.50")


def test_equal_amounts_do_not_look_alike(db):
    engine, factory = db
    with factory() as s:
        s.add(Account(id=1, user_id="u", name="B", opening_date=date(2026, 1, 1)))
        for _ in range(2):
            s.add(CashFlow(user_id="u", name="X", kind="income", amount=Decimal("10"), account_id=1, start_date=date(2026, 1, 1)))
        s.commit()
    a, b = _raw(engine, "SELECT amount FROM cash_flows")
    assert a != b


def test_existing_plain_values_are_read_then_encrypted(db, monkeypatch):
    engine, factory = db
    monkeypatch.setattr(settings, "data_encryption_key", "")
    with factory() as s:
        s.add(Account(id=1, user_id="u", name="B", opening_balance=Decimal("5"), opening_date=date(2026, 1, 1)))
        s.add(CashFlow(user_id="u", name="Pay", kind="income", amount=Decimal("77.10"), account_id=1, start_date=date(2026, 1, 1)))
        s.commit()
    assert _raw(engine, "SELECT amount FROM cash_flows") == ["77.10"]
    monkeypatch.setattr(settings, "data_encryption_key", Fernet.generate_key().decode())
    with factory() as s:
        assert s.query(CashFlow).one().amount == Decimal("77.10")  # plain still readable
    encrypt_existing_values(engine)
    assert _raw(engine, "SELECT amount FROM cash_flows")[0].startswith("enc1:")
    with factory() as s:
        assert s.query(CashFlow).one().amount == Decimal("77.10")


def test_wrong_key_is_an_error_not_garbage(db, monkeypatch):
    engine, factory = db
    with factory() as s:
        s.add(Account(id=1, user_id="u", name="B", opening_balance=Decimal("9"), opening_date=date(2026, 1, 1)))
        s.commit()
    monkeypatch.setattr(settings, "data_encryption_key", Fernet.generate_key().decode())
    with factory() as s, pytest.raises(RuntimeError, match="does not match"):
        s.query(Account).one()


def test_a_malformed_key_stops_start_up(monkeypatch):
    monkeypatch.setattr(settings, "data_encryption_key", "not-a-key")
    with pytest.raises(RuntimeError, match="not a valid key"):
        crypto.check_key()
