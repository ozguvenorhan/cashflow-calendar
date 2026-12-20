import time
from datetime import date

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import auth
from app.config import settings
from app.database import Base, get_db
from app.main import app

TENANT = "11111111-1111-1111-1111-111111111111"
CLIENT = "22222222-2222-2222-2222-222222222222"

_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(autouse=True)
def sign_in_off_by_default(monkeypatch):
    """Tests must not depend on whatever Entra IDs the developer's .env contains."""
    monkeypatch.setattr(settings, "azure_tenant_id", "")
    monkeypatch.setattr(settings, "azure_client_id", "")


@pytest.fixture()
def db_session_factory():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def client(db_session_factory, monkeypatch):
    def override_db():
        db = db_session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    auth._provisioned.clear()
    yield TestClient(app)
    app.dependency_overrides.clear()
    auth._provisioned.clear()


def register(db, user_id: str = "", email: str = "") -> None:
    """Put someone on the list of people allowed in (by object id, or by email alone)."""
    from app.models import User

    db.add(User(id=user_id or auth.pending_id(email), name="", email=email.lower()))
    db.commit()


@pytest.fixture()
def entra(monkeypatch, db_session_factory):
    """Turn sign-in on (with user-a, user-b and sub-1 registered) and verify tokens with our test key."""
    monkeypatch.setattr(settings, "azure_tenant_id", TENANT)
    monkeypatch.setattr(settings, "azure_client_id", CLIENT)
    monkeypatch.setattr(auth, "_signing_key", lambda token: _key.public_key())

    class _FixedDate(date):  # the auto-created Budget opens "today"; keep the tests' fixed dates valid
        @classmethod
        def today(cls):
            return cls(2026, 12, 13)

    monkeypatch.setattr(auth, "date", _FixedDate)
    with db_session_factory() as db:
        for uid in ("user-a", "user-b", "sub-1"):
            register(db, uid)


def make_token(oid="user-a", *, key=_key, **overrides):
    claims = {
        "iss": f"https://login.microsoftonline.com/{TENANT}/v2.0",
        "aud": CLIENT,
        "exp": int(time.time()) + 3600,
        "oid": oid,
        "name": f"Name of {oid}",
        "preferred_username": f"{oid}@example.com",
        "scp": "access_as_user",
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256")


def bearer(oid="user-a", **kw):
    return {"Authorization": f"Bearer {make_token(oid, **kw)}"}


EVENT = {"title": "Dentist", "start_date": "2026-12-20", "end_date": "2026-12-20"}
FLOW = {"name": "Salary", "kind": "income", "amount": 100, "start_date": "2026-12-15", "recurrence": "monthly"}


# ---- sign-in off -----------------------------------------------------------------------

def test_without_sign_in_everything_belongs_to_the_local_user(client):
    me = client.get("/api/me").json()
    assert me["id"] == "local" and me["auth_enabled"] is False
    accounts = client.get("/api/accounts").json()
    assert [a["name"] for a in accounts] == ["Budget"]


# ---- token validation ------------------------------------------------------------------

def test_requests_without_a_token_are_rejected(client, entra):
    assert client.get("/api/events?start=2026-12-01&end=2026-12-31").status_code == 401
    assert client.get("/api/health").status_code == 200  # health stays public


def test_valid_token_identifies_the_user(client, entra):
    me = client.get("/api/me", headers=bearer("user-a")).json()
    assert me == {"id": "user-a", "name": "Name of user-a", "email": "user-a@example.com", "auth_enabled": True}


def test_v1_style_token_is_accepted(client, entra):
    token = make_token(iss=f"https://sts.windows.net/{TENANT}/", aud=f"api://{CLIENT}")
    assert client.get("/api/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": "someone-elses-api"},
        {"iss": "https://login.microsoftonline.com/other-tenant/v2.0"},
        {"exp": int(time.time()) - 60},
        {"exp": None},
        {"aud": None},
    ],
    ids=["wrong-audience", "wrong-tenant", "expired", "no-expiry", "no-audience"],
)
def test_bad_tokens_are_rejected(client, entra, overrides):
    r = client.get("/api/me", headers=bearer("user-a", **overrides))
    assert r.status_code == 401


def test_token_signed_with_another_key_is_rejected(client, entra):
    token = make_token("user-a", key=_other_key)
    assert client.get("/api/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_token_without_the_api_scope_is_forbidden(client, entra):
    assert client.get("/api/me", headers=bearer("user-a", scp="User.Read")).status_code == 403
    assert client.get("/api/me", headers=bearer("user-a", scp=None)).status_code == 403


def test_garbage_token_is_rejected(client, entra):
    r = client.get("/api/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401


def test_user_id_falls_back_to_sub(client, entra):
    assert client.get("/api/me", headers=bearer(oid=None, sub="sub-1")).json()["id"] == "sub-1"


# ---- per-user data ---------------------------------------------------------------------

def test_everyone_shares_one_common_budget_account(client, entra):
    a = client.get("/api/accounts", headers=bearer("user-a")).json()
    b = client.get("/api/accounts", headers=bearer("user-b")).json()
    assert [x["name"] for x in a] == ["Budget"] and a[0]["shared"] is True
    assert [x["id"] for x in a] == [x["id"] for x in b]
    assert a[0]["owned"] is True and b[0]["owned"] is False


def test_events_are_private(client, entra):
    created = client.post("/api/events", json=EVENT, headers=bearer("user-a")).json()
    q = "/api/events?start=2026-12-01&end=2026-12-31"
    assert len(client.get(q, headers=bearer("user-a")).json()) == 1
    assert client.get(q, headers=bearer("user-b")).json() == []

    url = f"/api/events/{created['id']}"
    assert client.get(url, headers=bearer("user-b")).status_code == 404
    assert client.put(url, json={**EVENT, "title": "Hacked"}, headers=bearer("user-b")).status_code == 404
    assert client.delete(url, headers=bearer("user-b")).status_code == 404
    assert client.get(url, headers=bearer("user-a")).json()["title"] == "Dentist"


def _private_account(client, who, name="Savings"):
    return client.post(
        "/api/accounts",
        json={"name": name, "kind": "savings", "opening_date": "2026-12-01", "shared": False},
        headers=bearer(who),
    ).json()


def test_private_accounts_and_their_cash_flows_stay_private(client, entra):
    mine = _private_account(client, "user-a")
    assert mine["shared"] is False
    assert [a["name"] for a in client.get("/api/accounts", headers=bearer("user-b")).json()] == ["Budget"]

    flow = client.post("/api/cash-flows", json={**FLOW, "account_id": mine["id"]}, headers=bearer("user-a")).json()
    assert client.get("/api/cash-flows", headers=bearer("user-b")).json() == []
    days = client.get("/api/cashflow/days?start=2026-12-14&end=2026-12-16", headers=bearer("user-b")).json()
    assert all(d["items"] == [] for d in days)

    fid = flow["id"]
    common = client.get("/api/accounts", headers=bearer("user-b")).json()[0]["id"]
    assert client.put(f"/api/cash-flows/{fid}", json={**FLOW, "account_id": common}, headers=bearer("user-b")).status_code == 404
    assert client.delete(f"/api/cash-flows/{fid}", headers=bearer("user-b")).status_code == 404

    # can't use someone else's private account, nor move money into it
    assert client.post("/api/cash-flows", json={**FLOW, "account_id": mine["id"]}, headers=bearer("user-b")).status_code == 400
    transfer = {**FLOW, "kind": "transfer", "account_id": common, "to_account_id": mine["id"], "recurrence": "once"}
    assert client.post("/api/cash-flows", json=transfer, headers=bearer("user-b")).status_code == 400

    url = f"/api/accounts/{mine['id']}"
    assert client.put(url, json={"name": "x", "opening_date": "2026-12-01"}, headers=bearer("user-b")).status_code == 404
    assert client.delete(url, headers=bearer("user-b")).status_code == 404


def test_cash_flows_on_a_common_account_are_shared(client, entra):
    common = client.get("/api/accounts", headers=bearer("user-a")).json()[0]["id"]
    flow = client.post("/api/cash-flows", json={**FLOW, "account_id": common}, headers=bearer("user-a")).json()

    seen = client.get("/api/cash-flows", headers=bearer("user-b")).json()
    assert [f["id"] for f in seen] == [flow["id"]]
    days = client.get("/api/cashflow/days?start=2026-12-14&end=2026-12-16", headers=bearer("user-b")).json()
    assert [i["flow_id"] for i in days[1]["items"]] == [flow["id"]]

    url = f"/api/cash-flows/{flow['id']}"
    assert client.put(url, json={**FLOW, "name": "Raise", "account_id": common}, headers=bearer("user-b")).json()["name"] == "Raise"
    assert client.delete(url, headers=bearer("user-b")).status_code == 204
    assert client.get("/api/cash-flows", headers=bearer("user-a")).json() == []


def test_transfer_between_common_and_private_hides_the_private_side(client, entra):
    common = client.get("/api/accounts", headers=bearer("user-a")).json()[0]["id"]
    mine = _private_account(client, "user-a")
    transfer = {**FLOW, "kind": "transfer", "account_id": common, "to_account_id": mine["id"], "recurrence": "once"}
    fid = client.post("/api/cash-flows", json=transfer, headers=bearer("user-a")).json()["id"]

    days = client.get("/api/cashflow/days?start=2026-12-14&end=2026-12-16", headers=bearer("user-b")).json()
    assert str(mine["id"]) not in days[0]["balances"]
    # visible to user-b through the common side, but they can't change the owner's private side
    assert client.delete(f"/api/cash-flows/{fid}", headers=bearer("user-b")).status_code == 403
    assert client.delete(f"/api/cash-flows/{fid}", headers=bearer("user-a")).status_code == 204


def test_sharing_a_private_account_is_one_way_and_creator_only(client, entra):
    mine = _private_account(client, "user-a")
    body = {"name": "Savings", "kind": "savings", "opening_date": "2026-12-01", "shared": True}
    url = f"/api/accounts/{mine['id']}"
    assert client.put(url, json=body, headers=bearer("user-b")).status_code == 404  # can't even see it
    assert client.put(url, json=body, headers=bearer("user-a")).json()["shared"] is True
    assert mine["id"] in [a["id"] for a in client.get("/api/accounts", headers=bearer("user-b")).json()]

    # other people can now edit it, but not make it private again
    assert client.put(url, json={**body, "name": "Joint"}, headers=bearer("user-b")).json()["name"] == "Joint"
    assert client.put(url, json={**body, "shared": False}, headers=bearer("user-a")).status_code == 409


def test_the_last_common_account_cannot_be_deleted(client, entra):
    common = client.get("/api/accounts", headers=bearer("user-b")).json()[0]["id"]
    _private_account(client, "user-b")  # having a private one doesn't make the common one expendable
    assert client.delete(f"/api/accounts/{common}", headers=bearer("user-b")).status_code == 409


def test_last_visible_account_cannot_be_deleted(client, entra):
    mine = _private_account(client, "user-a")
    client.post("/api/accounts", json={"name": "Second", "opening_date": "2026-12-01", "shared": True}, headers=bearer("user-a"))
    client.get("/api/accounts", headers=bearer("user-b"))
    common = [a for a in client.get("/api/accounts", headers=bearer("user-a")).json() if a["name"] == "Budget"][0]
    assert client.delete(f"/api/accounts/{common['id']}", headers=bearer("user-a")).status_code == 204
    assert client.delete(f"/api/accounts/{mine['id']}", headers=bearer("user-a")).status_code == 204
    only = client.get("/api/accounts", headers=bearer("user-a")).json()
    assert [a["name"] for a in only] == ["Second"]
    assert client.delete(f"/api/accounts/{only[0]['id']}", headers=bearer("user-a")).status_code == 409


# ---- moving pre-sign-in data to a user --------------------------------------------------

def test_assign_local_data_moves_everything_and_replaces_the_starter_account(client, db_session_factory):
    from app.assign_data import assign_local_data

    acc = client.get("/api/accounts").json()[0]  # local user's Budget
    client.put(f"/api/accounts/{acc['id']}", json={"name": "Budget", "opening_balance": 500, "opening_date": "2026-12-01", "shared": True})
    client.post("/api/events", json=EVENT)
    client.post("/api/cash-flows", json={**FLOW, "account_id": acc["id"]})

    with db_session_factory() as db:
        # a signed-in user who has only an untouched private starter account (made before accounts could be common)
        from datetime import date
        from app.models import Account
        register(db, "user-a")
        db.add(Account(user_id="user-a", name="Budget", kind="budget", opening_date=date.today()))
        db.commit()

        dry = assign_local_data(db, "user-a", apply=False)
        assert dry == {"events": 1, "accounts": 1, "cash_flows": 1}
        assert assign_local_data(db, "user-a", apply=False) == dry  # dry run changes nothing

        assign_local_data(db, "user-a", apply=True)

    with db_session_factory() as db:
        from sqlalchemy import select
        from app.models import Account, CashFlow, Event

        for model, expected in ((Event, 1), (Account, 1), (CashFlow, 1)):
            assert len(db.scalars(select(model).where(model.user_id == "user-a")).all()) == expected
            assert db.scalars(select(model).where(model.user_id == "local")).all() == []
        account = db.scalars(select(Account).where(Account.user_id == "user-a")).one()
        assert float(account.opening_balance) == 500  # the real account, not the empty starter


def test_assign_local_data_refuses_to_merge_into_a_user_with_data(client, db_session_factory):
    from app.assign_data import assign_local_data

    with db_session_factory() as db:
        register(db, "user-a")
        auth._provision_account(db, "user-a")
        db.commit()
    with db_session_factory() as db:
        from app.models import Event
        db.add(Event(user_id="user-a", title="mine", start_date=__import__("datetime").date(2026, 12, 1), end_date=__import__("datetime").date(2026, 12, 1)))
        db.commit()
        with pytest.raises(ValueError, match="events"):
            assign_local_data(db, "user-a", apply=True)
        with pytest.raises(ValueError):
            assign_local_data(db, "local")


# ---- first sign-in sends many requests at once ------------------------------------------

def test_first_sign_in_with_parallel_requests_creates_one_user_and_one_account(tmp_path, entra):
    """Regression: parallel first requests used to race on creating the user (HTTP 500)."""
    from concurrent.futures import ThreadPoolExecutor

    from sqlalchemy import func, select

    from app.models import Account, User

    # a real file database, so threads get separate connections like MySQL does
    engine = create_engine(f"sqlite:///{tmp_path / 'race.db'}", connect_args={"check_same_thread": False, "timeout": 30})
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
    with factory() as db:
        register(db, "brand-new-user")
    try:
        client = TestClient(app)
        urls = [
            "/api/events?start=2026-12-01&end=2026-12-31",
            "/api/accounts",
            "/api/cash-flows",
            "/api/cashflow/days?start=2026-12-01&end=2026-12-31",
            "/api/me",
        ] * 3
        headers = bearer("brand-new-user")
        with ThreadPoolExecutor(max_workers=len(urls)) as pool:
            statuses = list(pool.map(lambda u: client.get(u, headers=headers).status_code, urls))
        assert statuses == [200] * len(urls)

        with factory() as db:
            assert db.scalar(select(func.count()).select_from(User).where(User.id == "brand-new-user")) == 1
            assert db.scalar(select(func.count()).select_from(Account).where(Account.user_id == "brand-new-user")) == 1
    finally:
        app.dependency_overrides.clear()
        auth._provisioned.clear()


# ---- only registered accounts may sign in -------------------------------------------------

def user_rows(db_session_factory):
    from sqlalchemy import select

    from app.models import Account, User

    with db_session_factory() as db:
        return (
            [u.id for u in db.scalars(select(User))],
            [a.user_id for a in db.scalars(select(Account))],
        )


def test_unregistered_account_is_refused_and_nothing_is_created(client, entra, db_session_factory):
    before = user_rows(db_session_factory)
    for url in ("/api/me", "/api/accounts", "/api/events?start=2026-12-01&end=2026-12-31"):
        r = client.get(url, headers=bearer("stranger"))
        assert r.status_code == 403, url
        assert "isn't registered" in r.json()["detail"]
    r = client.post("/api/events", json=EVENT, headers=bearer("stranger"))
    assert r.status_code == 403
    assert user_rows(db_session_factory) == before  # no user, no starter account, no data


def test_refusal_names_the_email_so_the_owner_knows_who_to_add(client, entra):
    r = client.get("/api/me", headers=bearer("stranger", preferred_username="Jane@Example.com"))
    assert r.status_code == 403 and "jane@example.com" in r.json()["detail"]


def test_registering_by_email_binds_the_account_on_first_sign_in(client, entra, db_session_factory):
    with db_session_factory() as db:
        register(db, email="Newbie@Example.com")  # stored lower-case, matched case-insensitively
    r = client.get("/api/me", headers=bearer("new-oid", preferred_username="NEWBIE@example.com"))
    assert r.status_code == 200 and r.json()["id"] == "new-oid"
    assert [a["name"] for a in client.get("/api/accounts", headers=bearer("new-oid", preferred_username="NEWBIE@example.com")).json()] == ["Budget"]

    ids, _ = user_rows(db_session_factory)
    assert "new-oid" in ids and not any(i.startswith("pending:") for i in ids)  # placeholder replaced

    # now bound to the object id: works even if the email claim is missing or different
    assert client.get("/api/me", headers=bearer("new-oid", preferred_username=None)).status_code == 200
    # someone else with the same email but another object id is refused: the email is spent
    assert client.get("/api/me", headers=bearer("impostor", preferred_username="newbie@example.com")).status_code == 403


def test_email_registration_matches_guest_account_format(client, entra, db_session_factory):
    with db_session_factory() as db:
        register(db, email="jane@example.org")
    guest = "jane_example.org#EXT#@contoso.onmicrosoft.com"
    r = client.get("/api/me", headers=bearer("guest-oid", preferred_username=guest))
    assert r.status_code == 200


def test_removing_a_user_locks_them_out_immediately(client, entra, db_session_factory):
    assert client.get("/api/me", headers=bearer("user-a")).status_code == 200  # signed in and cached
    from app.users import remove_user

    with db_session_factory() as db:
        assert "Removed" in remove_user(db, "user-a")
    assert client.get("/api/me", headers=bearer("user-a")).status_code == 403
    assert client.get("/api/accounts", headers=bearer("user-b")).status_code == 200  # others unaffected


def test_a_token_cannot_claim_the_local_user(client, entra):
    assert client.get("/api/me", headers=bearer("local")).status_code == 401


def test_sign_in_off_still_creates_the_local_user(client, db_session_factory):
    assert client.get("/api/me").json()["id"] == "local"
    ids, accounts = user_rows(db_session_factory)
    assert ids == ["local"] and accounts == ["local"]


def test_user_commands(db_session_factory):
    from app.users import add_user, list_users, remove_user

    with db_session_factory() as db:
        assert add_user(db, "Me@Example.com") == "Registered me@example.com"
        assert "already registered" in add_user(db, "me@example.com")
        assert add_user(db, "AAAAAAAA-1111-2222-3333-444444444444") == "Registered aaaaaaaa-1111-2222-3333-444444444444"
        with pytest.raises(ValueError):
            add_user(db, "not-an-email-or-id")
        states = {email: state for email, _id, state in list_users(db)}
        assert states["me@example.com"] == "waiting for first sign-in"
        assert "Removed" in remove_user(db, "ME@example.com")
        assert "not registered" in remove_user(db, "me@example.com")
        assert "not registered" in remove_user(db, "local")  # the built-in user can't be removed


def test_reminder_is_never_completed_but_action_can_be(client):
    base = {**EVENT, "completed": True}
    reminder = client.post("/api/events", json=base).json()
    assert reminder["kind"] == "reminder" and reminder["completed"] is False
    action = client.post("/api/events", json={**base, "kind": "action"}).json()
    assert action["kind"] == "action" and action["completed"] is True


def test_cash_flow_marker_color_is_optional_and_reaches_the_day_items(client):
    acc = client.get("/api/accounts").json()[0]
    base = {**FLOW, "account_id": acc["id"], "recurrence": "once", "start_date": "2027-01-15"}
    plain = client.post("/api/cash-flows", json=base).json()
    assert plain["marker_color"] == ""
    marked = client.post("/api/cash-flows", json={**base, "marker_color": "#ef4444"}).json()
    assert marked["marker_color"] == "#ef4444"
    assert client.post("/api/cash-flows", json={**base, "marker_color": "red"}).status_code == 422
    days = client.get("/api/cashflow/days?start=2027-01-15&end=2027-01-15").json()
    assert sorted(i["marker_color"] for i in days[0]["items"]) == ["", "#ef4444"]


def test_theme_setting_is_kept_per_user(client, entra):
    a, b = bearer("user-a"), bearer("user-b")
    assert client.get("/api/settings", headers=a).json() == {"theme": "auto"}
    assert client.put("/api/settings", json={"theme": "dark"}, headers=a).json() == {"theme": "dark"}
    assert client.get("/api/settings", headers=a).json() == {"theme": "dark"}
    assert client.get("/api/settings", headers=b).json() == {"theme": "auto"}
    assert client.put("/api/settings", json={"theme": "pink"}, headers=a).status_code == 422
