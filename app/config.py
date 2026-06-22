from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables / .env."""

    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@db:5432/alemeno"
    DATABASE_URL_SYNC: str = "postgresql://postgres:postgres@db:5432/alemeno"
    REDIS_URL: str = "redis://redis:6379/0"

    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "llama-3.3-70b-versatile"

    UPLOAD_DIR: str = "/app/uploads"
    MAX_UPLOAD_BYTES: int = 10 * 1024 * 1024  # reject CSVs larger than 10 MB

    # Retention: keep only the N most recent jobs; older ones are evicted on
    # each new upload (their transactions/summary cascade-delete with them).
    MAX_RECENT_JOBS: int = 5

    # Connection pool sizing. The API serves many concurrent requests so it
    # gets a larger pool; the worker is IO/LLM-bound and holds connections only
    # briefly, so a small pool is plenty.
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10

    model_config = SettingsConfigDict(env_file=".env", extra="allow")


settings = Settings()
