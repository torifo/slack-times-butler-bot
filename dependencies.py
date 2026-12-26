from __future__ import annotations

from functools import lru_cache

from fastapi import HTTPException, Request
from slack_sdk.signature import SignatureVerifier

from handlers.digest_handler import DigestHandler
from repositories.digest_repository import DigestRepository
from repositories.message_repository import MessageRepository
from repositories.settings_repository import SettingsRepository
from repositories.tag_repository import TagRepository
from repositories.url_summary_repository import UrlSummaryRepository
from services.digest_schedule import DigestSchedule, cron_time
from services.digest_service import DigestService
from services.history_service import HistoryService
from services.kidzuki_service import KidzukiService
from services.llm_service import LlmService
from services.reaction_service import ReactionService
from services.search_service import SearchService
from services.slack_service import SlackService
from services.tag_service import TagService
from services.url_summary_service import UrlSummaryService
from services.welcome_service import WelcomeService
from settings import get_settings, split_ids


async def get_slack_body(request: Request) -> bytes:
    """Slack が署名した要求の本文だけを返す（時刻のずれは 5 分まで）。"""
    body = await request.body()
    if not SignatureVerifier(get_settings().slack_signing_secret).is_valid_request(body, dict(request.headers)):
        raise HTTPException(status_code=401)
    return body


def is_configured_channel(channel: str) -> bool:
    """times の中身をほかの場所に出さず、ほかの場所の投稿も取り込まないための確かめ。"""
    settings = get_settings()
    return bool(channel) and channel in (settings.source_channel, *split_ids(settings.post_target_channel))


@lru_cache(maxsize=1)
def get_message_repository() -> MessageRepository:
    repository = MessageRepository(get_settings().database_path)
    repository.initialize()
    return repository


@lru_cache(maxsize=1)
def get_digest_repository() -> DigestRepository:
    repository = DigestRepository(get_settings().database_path)
    repository.initialize()
    return repository


@lru_cache(maxsize=1)
def get_url_summary_repository() -> UrlSummaryRepository:
    repository = UrlSummaryRepository(get_settings().database_path)
    repository.initialize()
    return repository


@lru_cache(maxsize=1)
def get_tag_repository() -> TagRepository:
    repository = TagRepository(get_settings().database_path)
    repository.initialize()
    return repository


@lru_cache(maxsize=1)
def get_settings_repository() -> SettingsRepository:
    repository = SettingsRepository(get_settings().database_path)
    repository.initialize()
    return repository


@lru_cache(maxsize=1)
def get_slack_service() -> SlackService:
    return SlackService(bot_token=get_settings().slack_bot_token)


@lru_cache(maxsize=1)
def get_tag_service() -> TagService:
    return TagService()


@lru_cache(maxsize=1)
def get_kidzuki_service() -> KidzukiService:
    return KidzukiService()


@lru_cache(maxsize=1)
def get_llm_service() -> LlmService:
    return LlmService(get_settings())


@lru_cache(maxsize=1)
def get_history_service() -> HistoryService:
    return HistoryService(
        slack_service=get_slack_service(),
        repository=get_message_repository(),
        tag_service=get_tag_service(),
        kidzuki_service=get_kidzuki_service(),
    )


@lru_cache(maxsize=1)
def get_digest_service() -> DigestService:
    return DigestService(
        message_repository=get_message_repository(),
        digest_repository=get_digest_repository(),
        llm_service=get_llm_service(),
    )


@lru_cache(maxsize=1)
def get_digest_handler() -> DigestHandler:
    settings = get_settings()
    return DigestHandler(
        digest_service=get_digest_service(),
        schedule=DigestSchedule(
            daily=cron_time(settings.daily_digest_cron),
            offday=cron_time(settings.offday_digest_cron),
            weekly=cron_time(settings.weekly_digest_cron),
        ),
    )


@lru_cache(maxsize=1)
def get_url_summary_service() -> UrlSummaryService:
    return UrlSummaryService(
        repository=get_url_summary_repository(),
        llm_service=get_llm_service(),
    )


@lru_cache(maxsize=1)
def get_search_service() -> SearchService:
    return SearchService(repository=get_message_repository())


@lru_cache(maxsize=1)
def get_reaction_service() -> ReactionService:
    return ReactionService(
        slack_service=get_slack_service(),
        reaction_name=get_settings().url_reaction_name,
    )


@lru_cache(maxsize=1)
def get_welcome_service() -> WelcomeService:
    return WelcomeService()
