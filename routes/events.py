from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import BaseModel, Field

from dependencies import (
    get_history_service,
    get_reaction_service,
    get_settings,
    get_slack_body,
    get_slack_service,
    get_tag_repository,
    get_tag_service,
    get_url_summary_service,
    get_welcome_service,
    is_configured_channel,
)
from handlers.tag_handler import TagHandler
from handlers.url_handler import UrlHandler
from handlers.welcome_handler import WelcomeHandler
from settings import split_ids

router = APIRouter(prefix="/slack")
logger = logging.getLogger(__name__)


class SlackEnvelope(BaseModel):
    type: str
    challenge: str | None = None
    event: dict = Field(default_factory=dict)


@router.post("/events")
def handle_events(background_tasks: BackgroundTasks, slack_body: bytes = Depends(get_slack_body)) -> dict[str, str]:
    payload = SlackEnvelope.model_validate_json(slack_body)
    if payload.type == "url_verification":
        return {"challenge": payload.challenge or ""}

    # Slack は 3 秒以内に返事が無いと同じイベントを送り直すため、LLM を待つ処理は返事のあとに回す
    background_tasks.add_task(process_event, payload.event)
    return {"status": "accepted"}


def process_event(event: dict) -> None:
    event_type = event.get("type")
    if event_type == "message" and not event.get("bot_id"):
        url_handler = UrlHandler(
            url_summary_service=get_url_summary_service(),
            reaction_service=get_reaction_service(),
        )
        tag_handler = TagHandler(
            tag_service=get_tag_service(),
            tag_repository=get_tag_repository(),
        )
        channel = get_slack_service().resolve_channel_id(event, fallback=get_settings().source_channel)
        message_ts = event.get("ts", "")
        text = event.get("text", "")
        if not channel:
            logger.warning("Skipping message event because channel id could not be resolved. ts=%s", message_ts)
            return
        if not is_configured_channel(channel):
            return
        get_history_service().ingest_event_message(channel=channel, payload=event)
        if event.get("thread_ts") and text.lower().startswith("tag:"):
            tag_handler.apply_instruction(message_ts=event["thread_ts"], text=text)
        else:
            reply = url_handler.handle_message(
                channel=channel,
                message_ts=message_ts,
                text=text,
                explanation_level=get_settings().default_explanation_level,
            )
            if reply:
                get_slack_service().post_message(channel=channel, text=reply, thread_ts=message_ts)

    if event_type == "member_joined_channel":
        channel = get_slack_service().resolve_channel_id(event, fallback=next(iter(split_ids(get_settings().post_target_channel)), ""))
        if not is_configured_channel(channel):
            return
        WelcomeHandler(
            slack_service=get_slack_service(),
            welcome_service=get_welcome_service(),
        ).handle_member_joined(channel=channel, user_id=event.get("user", ""))
