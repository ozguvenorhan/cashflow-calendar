import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    # Where the SQLite database lives. The desktop app sets this to its per-user data folder.
    data_dir: str = ""
    # Full SQLAlchemy URL override (tests, experiments); empty = SQLite file in data_dir.
    database_url: str = ""

    # Latest prices: one background job fetches them. 0 turns it off.
    quote_interval_seconds: int = 300
    # How often to check that the daily price run happened (it catches up if it was missed). 0 = off.
    daily_check_seconds: int = 3600

    cors_origins: str = "http://localhost:4200"

    # Folder with the built Angular app. When set, the backend serves it too (desktop app).
    frontend_dir: str = ""

    def data_path(self) -> Path:
        path = Path(self.data_dir) if self.data_dir else BACKEND_DIR / "data"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{self.data_path() / 'planner.db'}"

    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
