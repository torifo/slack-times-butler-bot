from __future__ import annotations

import logging
from datetime import datetime

from slack_bolt import Ack, App, Respond

from dependencies import (
    get_digest_service,
    get_history_service,
    get_llm_service,
    get_search_service,
    get_settings,
    is_configured_channel,
)
from services.business_calendar import now_jst
from services.llm_service import LlmUnavailable

logger = logging.getLogger(__name__)

USAGE = """`/times` の使い方（返事は、あなただけに見えます）
• `/times digest today` 今日のまとめ（0 時から今まで）
• `/times digest week` 今週のまとめ（月曜から今まで）
• `/times search 言葉` 投稿を探す（例：/times search 設計）。空白で区切ると、全部を含む投稿だけを出します"""


def answer(words: list[str], now: datetime) -> str:
    get_history_service().sync_history(channel=get_settings().source_channel)
    if words[0] == "search":
        return get_search_service().search(" ".join(words[1:]), now)
    try:
        return get_digest_service().build_manual(words[1], now) or "まとめる投稿がまだありません"
    except LlmUnavailable:
        return "まとめを作れませんでした。少し待ってから、もう一度試してください"


def handle_times_command(command: dict, ack: Ack, respond: Respond) -> None:
    if not is_configured_channel(command.get("channel_id", "")):
        ack("`/times` は、times のチャンネルと、まとめを投稿するチャンネルの中でだけ使えます", response_type="ephemeral")
        return
    if not get_llm_service().is_owner(command.get("user_id", "")):
        ack("`/times` は、このチャンネルの持ち主だけが使えます", response_type="ephemeral")
        return

    words = command.get("text", "").lower().split()
    if words in (["digest", "today"], ["digest", "week"]):
        ack("まとめを作っています。30 秒ほどかかることがあります", response_type="ephemeral")
    elif len(words) >= 2 and words[0] == "search":
        ack("探しています", response_type="ephemeral")
    else:
        ack(USAGE, response_type="ephemeral")
        return

    try:
        text = answer(words, now_jst())
    except Exception:
        logger.exception("/times の返事を作れませんでした")
        text = "うまくいきませんでした。少し待ってから、もう一度試してください"
    respond(text, response_type="ephemeral")


def create_bolt_app(bot_token: str) -> App:
    app = App(token=bot_token)
    app.command("/times")(handle_times_command)
    return app
