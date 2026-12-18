"""Sign-in: validate Microsoft Entra ID access tokens and identify the calling user."""

import hashlib
import threading
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from datetime import date

from .config import settings
from .database import LEGACY_USER, get_db
from .models import Account, User

LOCAL_USER_ID = LEGACY_USER

_bearer = HTTPBearer(auto_error=False)
_jwks_client: jwt.PyJWKClient | None = None
_provisioned: set[str] = set()  # users whose starter account has been checked this run
_user_lock = threading.Lock()


@dataclass(frozen=True)
class CurrentUser:
    id: str
    name: str = ""
    email: str = ""


def _signing_key(token: str):
    """Public key that signed `token`, fetched from Entra ID (keys are cached)."""
    global _jwks_client
    if _jwks_client is None:
        _jwks_client = jwt.PyJWKClient(
            f"https://login.microsoftonline.com/{settings.azure_tenant_id}/discovery/v2.0/keys",
            lifespan=3600,
        )
    return _jwks_client.get_signing_key_from_jwt(token).key


def validate_token(token: str) -> dict:
    """Return the verified claims of an access token issued for this API, or raise 401."""
    tenant, client = settings.azure_tenant_id, settings.azure_client_id
    try:
        claims = jwt.decode(
            token,
            _signing_key(token),
            algorithms=["RS256"],
            # v1 tokens use api://<client>, v2 tokens use the bare client id
            audience=[client, f"api://{client}"],
            issuer=[
                f"https://login.microsoftonline.com/{tenant}/v2.0",
                f"https://sts.windows.net/{tenant}/",
            ],
            options={"require": ["exp", "iss", "aud"]},
        )
    except jwt.PyJWKClientConnectionError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Cannot reach Microsoft sign-in") from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, f"Invalid token: {exc}", headers={"WWW-Authenticate": "Bearer"}
        ) from exc

    scopes = str(claims.get("scp", "")).split()
    if settings.azure_required_scope not in scopes:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing scope '{settings.azure_required_scope}'")
    return claims


PENDING_PREFIX = "pending:"


def pending_id(email: str) -> str:
    """Placeholder id of a person registered by email, before their first sign-in."""
    return PENDING_PREFIX + hashlib.sha256(email.lower().encode()).hexdigest()[:32]


def email_candidates(claims: dict) -> list[str]:
    """Lower-cased addresses the token carries for this person, best first."""
    found: list[str] = []
    for key in ("email", "preferred_username", "upn"):
        value = str(claims.get(key) or "").strip().lower()
        if not value:
            continue
        found.append(value)
        if "#ext#" in value:  # guest account: jane_example.com#EXT#@tenant.onmicrosoft.com
            local, _, domain = value.split("#ext#")[0].rpartition("_")
            if local and domain:
                found.append(f"{local}@{domain}")
    return list(dict.fromkeys(found))


def _not_registered(who: str) -> HTTPException:
    return HTTPException(
        status.HTTP_403_FORBIDDEN,
        f"This account ({who}) isn't registered for this app. Ask the owner to add it.",
    )


def _provision_account(db: Session, user_id: str) -> None:
    """Everyone can see at least one account: the common Budget, made by whoever signs in first."""
    if not db.scalar(
        select(func.count())
        .select_from(Account)
        .where(or_(Account.user_id == user_id, Account.shared.is_(True)))
    ):
        db.add(Account(user_id=user_id, name="Budget", kind="budget", opening_date=date.today(), shared=True))


def _authorize(db: Session, claims: dict) -> CurrentUser:
    """Let a signed-in Microsoft account in only if the `users` table lists it.

    Registered by object id: matched directly. Registered by email: matched on the first sign-in
    and then bound to the object id, so later sign-ins no longer depend on the email claim.
    Nothing is created here; unknown accounts are refused.
    """
    user_id = str(claims.get("oid") or claims.get("sub") or "")
    if not user_id or user_id == LOCAL_USER_ID:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token has no usable user id")
    emails = email_candidates(claims)
    name = str(claims.get("name", ""))
    email = emails[0] if emails else ""

    # Looked up on every request (not cached) so removing a user takes effect immediately.
    row = db.get(User, user_id)
    if row is not None and user_id in _provisioned and (not email or row.email == email) and (not name or row.name == name):
        return CurrentUser(user_id, row.name, row.email)

    # First request of a sign-in (or details changed). A page load sends several requests at
    # once, so these take turns instead of racing to bind the same registration.
    with _user_lock:
        db.expire_all()
        row = db.get(User, user_id)
        if row is None and emails:
            row = db.scalars(
                select(User).where(User.id.like(f"{PENDING_PREFIX}%"), func.lower(User.email).in_(emails))
            ).first()
            if row is not None:
                db.execute(update(User).where(User.id == row.id).values(id=user_id))
                db.commit()
                row = db.get(User, user_id)
        if row is None:
            raise _not_registered(email or user_id)
        if email and row.email != email:
            row.email = email
        if name and row.name != name:
            row.name = name
        _provision_account(db, user_id)
        db.commit()
        _provisioned.add(user_id)
        return CurrentUser(user_id, row.name, row.email)


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> CurrentUser:
    if not settings.auth_enabled:
        return _local_user(db)
    if credentials is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Not signed in", headers={"WWW-Authenticate": "Bearer"}
        )
    return _authorize(db, validate_token(credentials.credentials))


def _local_user(db: Session) -> CurrentUser:
    """Sign-in is off: one built-in user, created on first use."""
    if LOCAL_USER_ID not in _provisioned:
        with _user_lock:
            if db.get(User, LOCAL_USER_ID) is None:
                db.add(User(id=LOCAL_USER_ID, name="Local user"))
            _provision_account(db, LOCAL_USER_ID)
            db.commit()
            _provisioned.add(LOCAL_USER_ID)
    return CurrentUser(LOCAL_USER_ID, "Local user")
