from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file='.env',
        env_file_encoding='utf-8',
        extra='ignore',
    )

    # ── Mode ──────────────────────────────────────────────────────────
    MODE: str = "test"

    # ── Postgres (development mode) ──────────────────────────────────
    DEV_USERNAME: str = "postgres"
    DEV_PASSWORD: str = "postgres"
    DEV_HOST: str = "localhost"
    DEV_DB: str = "volleyball_analytics"
    DEV_PORT: int = 5432
    DEV_DRIVER: str = "postgresql"

    # ── SQLite (test mode) ────────────────────────────────────────────
    TEST_DB_URL: str = "sqlite:///./volleyball_analytics.db"

    # ── App ───────────────────────────────────────────────────────────
    PROJECT_NAME: str = "volleyball_analytics"
    API_PREFIX: str = "/api/"

    # ── Redis (RQ worker queue) ──────────────────────────────────────
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0

    # ── CORS ──────────────────────────────────────────────────────────
    # Comma-separated list parsed into a list below.
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:8000,http://localhost:3000"

    # ── Voli AI coach ─────────────────────────────────────────────────
    GROQ_API_KEY: str = ""

    # ── Helpers ───────────────────────────────────────────────────────
    def get_development_db_uri(self) -> str:
        return (
            f"{self.DEV_DRIVER}://{self.DEV_USERNAME}:{self.DEV_PASSWORD}"
            f"@{self.DEV_HOST}:{self.DEV_PORT}/{self.DEV_DB}"
        )

    def get_test_uri(self) -> str:
        return self.TEST_DB_URL

    def get_db_uri(self) -> str:
        return self.get_test_uri() if self.MODE == "test" else self.get_development_db_uri()

    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


settings = Settings()
