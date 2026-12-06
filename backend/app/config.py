from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://notes:change-me@localhost:5432/notes"
    cors_origins: str = "http://localhost:5173"
    # Cookie is always HttpOnly + SameSite=Lax; disable Secure only for plain-http local dev.
    cookie_secure: bool = True
    session_days: int = 7
    # open: anyone can sign up; invite: a valid invite code is required; closed: no signups.
    # Defaults to the safe choice; local dev sets SIGNUP_MODE=open.
    signup_mode: Literal["open", "invite", "closed"] = "invite"
    login_max_failures: int = 5
    login_window_minutes: int = 10
    signup_max_per_hour: int = 10
    # Each argon2 hash takes 64 MiB and a full CPU core for a moment. Cap how many run at once so
    # a burst of logins queues instead of pushing a small host into swap. A request that waits
    # longer than the timeout for a slot gets 503 + Retry-After instead of hashing.
    password_hash_concurrency: int = Field(default=2, ge=1)
    password_hash_timeout_seconds: float = Field(default=30, gt=0)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
