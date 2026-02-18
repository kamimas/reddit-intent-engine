"""
Application configuration using pydantic-settings.

Loads from .env file in the backend directory.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file="backend/.env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App
    app_name: str = "Reddit Intent Engine"
    app_version: str = "0.1.0"
    debug: bool = False

    # CORS
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:3001"]

    # LLM
    gemini_api_key: str = ""

    # Data paths
    data_dir: str = "backend/data"
    context_path: str = "backend/data/context.md"
    strategy_path: str = "backend/data/strategy.json"
    db_path: str = "backend/data/leads.db"

    # Scheduler
    monitor_interval_minutes: int = 30

    # Auth
    auth_password: str = "changeme"

    # Reddit
    reddit_rate_limit_delay: float = 6.0  # Seconds between requests
    reddit_user_agent: str = "RedditIntentEngine/0.1 (Intent Monitoring Bot)"


settings = Settings()
