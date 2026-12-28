from __future__ import annotations

import html
import re
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from models.digest import DigestResult
from repositories.digest_repository import DigestRepository
from repositories.message_repository import MessageRepository
from services.business_calendar import JST
from services.digest_schedule import DigestPeriod, day_label
from services.llm_service import LlmService


class DigestService:
    def __init__(
        self,
        message_repository: MessageRepository,
        digest_repository: DigestRepository,
        llm_service: LlmService,
    ):
        self.message_repository = message_repository
        self.digest_repository = digest_repository
        self.llm_service = llm_service

    def build(self, period: DigestPeriod, now: datetime) -> DigestResult | None:
        stored = self.digest_repository.get(period.key)
        if stored:
            return stored
        digest = self._generate(period)
        if digest and period.end_at <= now:
            self.digest_repository.save(digest_key=period.key, digest=digest)
        return digest

    def build_manual(self, span: str, now: datetime) -> str | None:
        """手動のまとめは定時の記録を読まず、保存もしない。"""
        today = now.astimezone(JST).date()
        if span == "week":
            monday = today - timedelta(days=today.weekday())
            period = DigestPeriod("week", f"{day_label(monday)}から今まで", datetime.combine(monday, time(), JST), now)
        else:
            period = DigestPeriod("day", day_label(today), datetime.combine(today, time(), JST), now)
        return self._format_post(self._generate(period))

    def _generate(self, period: DigestPeriod) -> DigestResult | None:
        messages = self.message_repository.list_messages_between(start_at=period.start_at, end_at=period.end_at)
        if not any(self.llm_service.is_owner(message.user_id) for message in messages):
            return None
        parents = {
            message.thread_ts: self.message_repository.get_text(message.thread_ts)
            for message in messages
            if message.thread_ts and message.thread_ts != message.message_ts
        }
        return self.llm_service.build_digest(period=period, messages=messages, parents=parents)

    def build_post(self, period: DigestPeriod, now: datetime) -> str | None:
        return self._format_post(self.build(period, now))

    @staticmethod
    def _format_post(digest: DigestResult | None) -> str | None:
        if not digest:
            return None
        return "\n".join([f"*{digest.period_label}のまとめ*", digest.headline, *(f"• {item}" for item in digest.items)])

    def format_canvas(self, generated_at: datetime) -> str | None:
        # shortcut: 毎回まるごと書き直す。1 回に送れるのは 1 MiB までなので、超える前に年ごとの Canvas に分ける
        weeks: dict[date, list[tuple[date, bool, str, DigestResult]]] = defaultdict(list)
        for key, digest in self.digest_repository.list_all():
            kind, _, value = key.partition(":")
            day = date.fromisoformat(value)
            weeks[day - timedelta(days=day.weekday())].append((day, kind == "day", kind, digest))
        if not weeks:
            return None

        lines = [f"更新日時: {generated_at:%Y-%m-%d %H:%M}", ""]
        for monday in sorted(weeks, reverse=True):
            lines += [f"## {monday.year}年{monday.month}月{monday.day}日の週", ""]
            entries = sorted(weeks[monday], key=lambda entry: entry[:2])
            for _, _, _, digest in (entry for entry in entries if entry[2] == "week"):
                lines += self._canvas_block(digest)
            for _, _, _, digest in (entry for entry in entries if entry[2] != "week"):
                lines += [f"### {digest.period_label}", "", *self._canvas_block(digest)]
        return "\n".join(lines).strip()

    @staticmethod
    def _canvas_block(digest: DigestResult) -> list[str]:
        # Canvas の Markdown は、空の行を挟まないと次の行と 1 つの段落につながる
        block = [f"**{digest.headline}**", ""]
        if digest.items:
            # 行の後ろのリンクは Slack の記法で保存してあるため、Canvas の Markdown に直す
            items = (re.sub(r"<(https?://[^|<>]+)\|([^<>]+)>", DigestService._markdown_link, item) for item in digest.items)
            block += [*(f"- {item}" for item in items), ""]
        return block

    @staticmethod
    def _markdown_link(link: re.Match[str]) -> str:
        url = html.unescape(link[1]).replace("(", "%28").replace(")", "%29")
        return f"[{link[2]}]({url})"
