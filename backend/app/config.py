from pathlib import Path
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    db_host: str = "localhost"
    db_port: int = 3309
    db_user: str = "root"
    db_password: str = ""
    db_name: str = "calendar_app"

    # Full SQLAlchemy URL override; when empty, a MySQL URL is built from the db_* fields.
    database_url: str = ""

    # Latest prices: one background job fetches them for everybody. 0 turns it off.
    quote_interval_seconds: int = 300
    # How often to check that the daily price run happened (it catches up if it was missed). 0 = off.
    daily_check_seconds: int = 3600

    # Key that encrypts money values in the database (make one: python -m app.crypto). Empty = plain text.
    data_encryption_key: str = ""

    cors_origins: str = "http://localhost:4200"

    # Microsoft Entra ID. Leave both empty to run without sign-in (single 'local' user).
    azure_tenant_id: str = ""
    azure_client_id: str = ""
    azure_required_scope: str = "access_as_user"

    @property
    def auth_enabled(self) -> bool:
        return bool(self.azure_tenant_id and self.azure_client_id)

    def server_url(self) -> str:
        """MySQL URL without a database, used to create the database if missing."""
        return (
            f"mysql+pymysql://{quote_plus(self.db_user)}:{quote_plus(self.db_password)}"
            f"@{self.db_host}:{self.db_port}"
        )

    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"{self.server_url()}/{self.db_name}?charset=utf8mb4"

    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
