from collections.abc import Iterator

from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


engine = create_engine(settings.sqlalchemy_url(), pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def ensure_database() -> None:
    """Create the MySQL database if it does not exist yet, then create the tables."""
    if engine.dialect.name == "mysql":
        server_engine = create_engine(settings.server_url())
        with server_engine.begin() as conn:
            conn.execute(
                text(
                    f"CREATE DATABASE IF NOT EXISTS `{settings.db_name}` "
                    "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
            )
        server_engine.dispose()

    from . import models  # noqa: F401  (registers tables on Base.metadata)

    drop_day_notes(engine)
    migrate_to_per_user(engine)
    Base.metadata.create_all(engine)
    migrate_shares_to_holdings(engine)
    add_missing_columns(engine)
    encrypt_existing_values(engine)


# Rows created before accounts existed belong to the 'local' user (sign-in off).
LEGACY_USER = "local"


def migrate_to_per_user(eng: Engine) -> None:
    """Add user_id to tables created before data was per-user (MySQL; fresh databases skip this)."""
    if eng.dialect.name != "mysql":
        return
    insp = inspect(eng)
    existing = set(insp.get_table_names())
    with eng.begin() as conn:
        for table in ("events", "accounts", "cash_flows"):
            if table not in existing:
                continue
            if "user_id" in {c["name"] for c in insp.get_columns(table)}:
                continue
            conn.execute(
                text(f"ALTER TABLE `{table}` ADD COLUMN user_id VARCHAR(64) NOT NULL DEFAULT '{LEGACY_USER}'")
            )
            conn.execute(text(f"ALTER TABLE `{table}` ALTER COLUMN user_id DROP DEFAULT"))
            conn.execute(text(f"CREATE INDEX ix_{table}_user_id ON `{table}` (user_id)"))


def drop_day_notes(eng: Engine) -> None:
    """Day notes were removed (plans replace them): drop the old table if it is still there."""
    with eng.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS day_notes"))


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Columns added after a table first existed (create_all only creates whole tables).
NEW_COLUMNS = [
    ("cash_flows", "marker_color", "VARCHAR(7) NOT NULL DEFAULT ''"),
    # Plans that existed before kinds had a tick box, so they stay action items.
    ("events", "kind", "VARCHAR(10) NOT NULL DEFAULT 'action'"),
    ("accounts", "shared", "TINYINT(1) NOT NULL DEFAULT 0"),
    ("users", "watchlist_seeded", "TINYINT(1) NOT NULL DEFAULT 0"),
    ("users", "theme", "VARCHAR(10) NOT NULL DEFAULT 'auto'"),
    ("sold_holdings", "account_id", "INT NULL"),
    ("sold_holdings", "cash_flow_id", "INT NULL"),
    ("stock_info", "live_price", "DOUBLE NULL"),
    ("stock_info", "live_date", "DATE NULL"),
    ("stock_info", "live_at", "DATETIME NULL"),
    ("stock_info", "history_years", "INT NOT NULL DEFAULT 1"),
    ("stock_info", "sector", "VARCHAR(80) NOT NULL DEFAULT ''"),
    ("stock_info", "industry", "VARCHAR(160) NOT NULL DEFAULT ''"),
    ("stock_info", "is_broad", "TINYINT(1) NOT NULL DEFAULT 0"),
    ("stock_info", "fetch_failed_at", "DATETIME NULL"),
    ("stock_info", "fetch_error", "VARCHAR(200) NOT NULL DEFAULT ''"),
]


def migrate_shares_to_holdings(eng: Engine) -> None:
    """Move the old single 'shares' number of each followed stock into a holding row.

    The amount paid wasn't recorded then, so those holdings have no 'money put in' until the
    owner adds it. Runs once: afterwards the old column is gone.
    """
    insp = inspect(eng)
    if "watch_items" not in insp.get_table_names():
        return
    if "shares" not in {c["name"] for c in insp.get_columns("watch_items")}:
        return
    with eng.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO holdings (user_id, watch_item_id, shares, invested, created_at) "
                "SELECT user_id, id, shares, NULL, CURRENT_TIMESTAMP FROM watch_items WHERE shares > 0"
            )
        )
        conn.execute(text("ALTER TABLE watch_items DROP COLUMN shares"))


def add_missing_columns(eng: Engine) -> None:
    insp = inspect(eng)
    with eng.begin() as conn:
        for table, column, ddl in NEW_COLUMNS:
            if column not in {c["name"] for c in insp.get_columns(table)}:
                conn.execute(text(f"ALTER TABLE `{table}` ADD COLUMN {column} {ddl}"))


# Money columns kept as encrypted text (see crypto.py).
ENCRYPTED_COLUMNS = [
    ("accounts", "id", "opening_balance", False),
    ("cash_flows", "id", "amount", False),
    ("holdings", "id", "shares", False),
    ("holdings", "id", "invested", True),
    ("sold_holdings", "id", "shares", False),
    ("sold_holdings", "id", "invested", True),
    ("sold_holdings", "id", "proceeds", False),
]


def encrypt_existing_values(eng: Engine) -> None:
    """Turn the old DECIMAL money columns into text and encrypt what is already stored (safe to repeat).

    Without a key the columns are still converted, and the values stay plain until a key is set.
    """
    from .crypto import PREFIX, check_key, encrypt_text, fernet

    check_key()
    insp = inspect(eng)
    for table, pk, column, nullable in ENCRYPTED_COLUMNS:
        col = next(c for c in insp.get_columns(table) if c["name"] == column)
        if eng.dialect.name == "mysql" and "TEXT" not in str(col["type"]).upper():
            with eng.begin() as conn:
                conn.execute(text(f"ALTER TABLE `{table}` MODIFY `{column}` TEXT {'NULL' if nullable else 'NOT NULL'}"))
        if fernet() is None:
            continue
        with eng.begin() as conn:
            rows = conn.execute(
                text(f"SELECT `{pk}`, `{column}` FROM `{table}` WHERE `{column}` IS NOT NULL AND `{column}` NOT LIKE :p"),
                {"p": PREFIX + "%"},
            ).all()
            for row_id, value in rows:
                conn.execute(
                    text(f"UPDATE `{table}` SET `{column}` = :v WHERE `{pk}` = :id"),
                    {"v": encrypt_text(str(value)), "id": row_id},
                )
