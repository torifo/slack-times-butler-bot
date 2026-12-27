from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from handlers.digest_handler import DigestHandler
from services.business_calendar import is_business_day, now_jst
from services.digest_schedule import is_first_business_day
from services.history_service import HistoryService
from services.llm_service import LlmUnavailable
from services.slack_service import SlackApiError, SlackService

logger = logging.getLogger(__name__)


def run_daily_digest(
    digest_handler: DigestHandler,
    history_service: HistoryService,
    slack_service: SlackService,
    source_channel: str,
    post_channels: list[str],
) -> str:
    current = now_jst()
    if not is_business_day(current.date()):
        return f"skip daily digest on holiday: {current.date().isoformat()}"
    history_service.sync_history(channel=source_channel)
    return post_digest(digest_handler.build_daily, current, slack_service, post_channels)


def run_offday_digest(
    digest_handler: DigestHandler,
    history_service: HistoryService,
    slack_service: SlackService,
    source_channel: str,
    post_channels: list[str],
) -> str:
    current = now_jst()
    if not is_first_business_day(current.date()):
        return f"skip offday digest: {current.date().isoformat()}"
    history_service.sync_history(channel=source_channel)
    return post_digest(digest_handler.build_offdays, current, slack_service, post_channels)


def post_digest(
    build: Callable[[datetime], str | None],
    current: datetime,
    slack_service: SlackService,
    post_channels: list[str],
) -> str:
    try:
        body = build(current)
    except LlmUnavailable:
        # 失敗の知らせは、設定で先頭に書いたチャンネルにだけ出す
        body = f"{current:%m/%d %H:%M} のまとめを作れませんでした。AI から返事がありませんでした"
        post_channels = post_channels[:1]
    if not body:
        return f"no posts to digest: {current.isoformat()}"
    for channel in post_channels:
        try:
            slack_service.post_message(channel=channel, text=body)
        except (SlackApiError, OSError) as error:
            reason = error.response.get("error") if isinstance(error, SlackApiError) else type(error).__name__
            logger.error("digest was not posted to %s: %s", channel, reason)
    return body
