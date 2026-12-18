from collections.abc import Iterator

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


engine = create_engine(settings.sqlalchemy_url(), pool_pre_ping=True)


@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_conn, _):
    """WAL lets the background price jobs write while the app reads."""
    if engine.dialect.name == "sqlite":
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=10000")
        cur.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def ensure_database() -> None:
    """Create the tables (and add columns newer versions need) in the SQLite database."""
    from . import models  # noqa: F401  (registers tables on Base.metadata)

    Base.metadata.create_all(engine)
    add_missing_columns(engine)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Columns added after a table first existed (create_all only creates whole tables).
NEW_COLUMNS = [
    ("accounts", "shared", "TINYINT(1) NOT NULL DEFAULT 0"),
    ("users", "watchlist_seeded", "TINYINT(1) NOT NULL DEFAULT 0"),
    ("stock_info", "live_price", "DOUBLE NULL"),
    ("stock_info", "live_date", "DATE NULL"),
    ("stock_info", "live_at", "DATETIME NULL"),
    ("stock_info", "history_years", "INT NOT NULL DEFAULT 1"),
    ("stock_info", "sector", "VARCHAR(80) NOT NULL DEFAULT ''"),
    ("stock_info", "industry", "VARCHAR(160) NOT NULL DEFAULT ''"),
]


def add_missing_columns(eng: Engine) -> None:
    insp = inspect(eng)
    with eng.begin() as conn:
        for table, column, ddl in NEW_COLUMNS:
            if column not in {c["name"] for c in insp.get_columns(table)}:
                conn.execute(text(f"ALTER TABLE `{table}` ADD COLUMN {column} {ddl}"))
