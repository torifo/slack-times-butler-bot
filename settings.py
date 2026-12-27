from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def split_ids(value: str) -> list[str]:
    """カンマ区切りの ID を、書いた順のまま重ねずに返す。"""
    return list(dict.fromkeys(part.strip() for part in value.split(",") if part.strip()))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "times-butler"
    database_path: Path = Field(default=Path("data/times_butler.sqlite3"), alias="DATABASE_PATH")

    slack_signing_secret: str = Field(default="", alias="SLACK_SIGNING_SECRET")
    slack_bot_token: str = Field(default="", alias="SLACK_BOT_TOKEN")
    slack_app_token: str = Field(default="", alias="SLACK_APP_TOKEN")
    source_channel: str = Field(default="", alias="SOURCE_CHANNEL")
    owner_user_ids: str = Field(default="", alias="OWNER_USER_IDS")
    post_target_channel: str = Field(default="", alias="POST_TARGET_CHANNEL")
    weekly_summary_canvas_id: str = Field(default="", alias="WEEKLY_SUMMARY_CANVAS_ID")

    daily_digest_cron: str = Field(default="30 18 * * *", alias="DAILY_DIGEST_CRON")
    weekly_digest_cron: str = Field(default="0 19 * * FRI", alias="WEEKLY_DIGEST_CRON")
    offday_digest_cron: str = Field(default="0 9 * * *", alias="OFFDAY_DIGEST_CRON")
    default_explanation_level: int = Field(default=2, alias="DEFAULT_EXPLANATION_LEVEL")
    url_reaction_name: str = Field(default="eyes", alias="URL_REACTION_NAME")

    japan_ai_api_key: str = Field(default="", alias="JAPAN_AI_API_KEY")
    japan_ai_user_id: str = Field(default="", alias="JAPAN_AI_USER_ID")
    japan_ai_base_url: str = Field(default="https://api.japan-ai.co.jp", alias="JAPAN_AI_BASE_URL")
    japan_ai_model: str = Field(default="", alias="JAPAN_AI_MODEL")
    japan_ai_fallback_model: str = Field(default="", alias="JAPAN_AI_FALLBACK_MODEL")
    japan_ai_chat_endpoint: str = Field(default="", alias="JAPAN_AI_CHAT_ENDPOINT")
    request_timeout_seconds: float = Field(default=120.0, alias="REQUEST_TIMEOUT_SECONDS")

    llm_gateway_url: str = Field(default="http://127.0.0.1:8100", alias="LLM_GATEWAY_URL")
    llm_gateway_url_backup: str = Field(default="http://127.0.0.1:8101", alias="LLM_GATEWAY_URL_BACKUP")
    llm_gateway_timeout_seconds: float = Field(default=180.0, alias="LLM_GATEWAY_TIMEOUT_SECONDS")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    return settings
