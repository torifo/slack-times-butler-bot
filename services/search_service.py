from __future__ import annotations

import re
from datetime import datetime

from repositories.message_repository import MessageRepository
from services.business_calendar import JST
from services.digest_schedule import day_label


class SearchService:
    def __init__(self, repository: MessageRepository):
        self.repository = repository

    def search(self, query: str, now: datetime, limit: int = 10) -> str:
        results = self.repository.search_messages(query.split(), limit=limit + 1)
        if not results:
            return "見つかりませんでした"
        if len(results) > limit:
            lines = [f"新しいものから {limit} 件を出しています"]
        else:
            lines = [f"{len(results)} 件見つかりました"]
        year = now.astimezone(JST).year
        for message in results[:limit]:
            day = message.created_at.astimezone(JST).date()
            label = day_label(day) if day.year == year else f"{day.year}/{day_label(day)}"
            # 題が URL のリンクは途中で切ると開けなくなるため（リンク）にし、題の付いたリンクは題だけにする
            text = re.sub(r"<https?://[^|<>]+(?:\|(?:https?://|[\w.-]+\.\w+/)[^<>]*)?>", "（リンク）", " ".join(message.text.split()))
            text = re.sub(r"<[^|<>]+\|([^<>]+)>", r"\1", text)
            if len(text) > 60:
                text = re.sub(r"<[^<>]*$", "", text[:60]) + "…"
            link = f" <{message.permalink}|開く>" if message.permalink else ""
            lines.append(f"• {label} {text}{link}")
        return "\n".join(lines)
