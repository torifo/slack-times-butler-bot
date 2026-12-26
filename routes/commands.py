from __future__ import annotations

from collections.abc import Callable
from urllib.parse import parse_qs

from dependencies import get_digest_handler, get_history_service, get_settings, get_slack_body, is_configured_channel
from services.business_calendar import now_jst
from services.llm_service import LlmUnavailable

from fastapi import APIRouter, Depends

from dependencies import get_search_service
from handlers.search_handler import SearchHandler

router = APIRouter(prefix="/slack")


@router.post("/commands/times")
def handle_times_command(slack_body: bytes = Depends(get_slack_body)) -> dict[str, str]:
    form = parse_qs(slack_body.decode())
    command_text = form.get("text", [""])[0].strip()
    now = now_jst()

    if not is_configured_channel(form.get("channel_id", [""])[0]):
        body = "このコマンドは、Bot に設定したチャンネルの中でだけ使えます"
    elif command_text.startswith("digest today"):
        body = _build_digest(lambda: get_digest_handler().build_daily(now))
    elif command_text.startswith("digest week"):
        body = _build_digest(lambda: get_digest_handler().build_weekly(now))
    elif command_text.startswith("sync"):
        imported = get_history_service().sync_history(channel=get_settings().source_channel)
        body = f"履歴同期を実行しました: {imported} 件"
    elif command_text.startswith("search"):
        query = command_text.removeprefix("search").strip()
        body = SearchHandler(get_search_service()).handle(query=query)
    else:
        body = "使えるコマンド: /times digest today | /times digest week | /times sync | /times search <keyword>"
    return {"response_type": "ephemeral", "text": body}


def _build_digest(build: Callable[[], str | None]) -> str:
    try:
        return build() or "まとめる投稿がまだありません"
    except LlmUnavailable:
        return "まとめを作れませんでした"
