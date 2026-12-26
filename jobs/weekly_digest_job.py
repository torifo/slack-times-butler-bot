from __future__ import annotations

from handlers.digest_handler import DigestHandler
from jobs.daily_digest_job import post_digest
from services.business_calendar import is_last_business_day_of_week, now_jst
from services.history_service import HistoryService
from services.slack_service import SlackService


def run_weekly_digest(
    digest_handler: DigestHandler,
    history_service: HistoryService,
    slack_service: SlackService,
    source_channel: str,
    post_channels: list[str],
    canvas_id: str = "",
) -> str:
    current = now_jst()
    if not is_last_business_day_of_week(current.date()):
        return f"skip weekly digest before last business day: {current.date().isoformat()}"
    history_service.sync_history(channel=source_channel)
    body = post_digest(digest_handler.build_weekly, current, slack_service, post_channels)
    canvas_markdown = digest_handler.build_canvas(current)
    if canvas_markdown:
        slack_service.replace_canvas(canvas_id=canvas_id, markdown=canvas_markdown)
    return body
