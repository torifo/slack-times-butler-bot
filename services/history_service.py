from __future__ import annotations

from datetime import UTC, datetime, timedelta
from threading import Lock

from slack_sdk.errors import SlackApiError

from models.message import MessageRecord
from repositories.message_repository import MessageRepository
from services.kidzuki_service import KidzukiService
from services.slack_service import SlackService
from services.tag_service import TagService
from services.text_utils import extract_urls, normalize_text


# shortcut: これより前に直された投稿・消された投稿は、手元に古いまま残る。困るなら広げる
SYNC_WINDOW = timedelta(days=10)

# 人が書いた投稿の種類。参加の知らせや、消された投稿の跡（tombstone）などは取り込まない
HUMAN_SUBTYPES = (None, "file_share", "thread_broadcast", "me_message")

QUOTE_LIMIT = 600


class HistoryService:
    def __init__(
        self,
        slack_service: SlackService,
        repository: MessageRepository,
        tag_service: TagService,
        kidzuki_service: KidzukiService,
    ):
        self.slack_service = slack_service
        self.repository = repository
        self.tag_service = tag_service
        self.kidzuki_service = kidzuki_service
        self._sync_lock = Lock()

    def sync_history(self, channel: str, since: datetime | None = None) -> int:
        """since より後の投稿を取り直し、Slack で消された投稿は手元からも消す。"""
        with self._sync_lock:
            since = since or datetime.now(UTC) - SYNC_WINDOW
            payloads = self.slack_service.fetch_channel_history(channel=channel, oldest=since)
            if not payloads:
                return 0
            kept = {item["ts"] for item in payloads if self.upsert_payload(channel=channel, payload=item)}
            self.repository.delete_missing(channel_id=channel, start_at=since, kept=kept)
            return len(kept)

    def upsert_payload(self, channel: str, payload: dict[str, object]) -> bool:
        if payload.get("bot_id") or payload.get("subtype") not in HUMAN_SUBTYPES:
            return False
        # スレッドの中だけの返信は、まとめで表に出さないよう取り込まない。チャンネルにも出した返信は取り込む
        if payload.get("thread_ts") not in (None, payload.get("ts")) and payload.get("subtype") != "thread_broadcast":
            return False
        text = str(payload.get("text") or "").strip()
        quotes = self._extract_quotes(payload)
        if not text and not quotes:
            return False
        message_ts = str(payload.get("ts", "")).strip()
        if not message_ts:
            return False
        permalink = self.repository.get_permalink(channel, message_ts)
        if not permalink:
            try:
                permalink = self.slack_service.get_permalink(channel=channel, message_ts=message_ts)
            except SlackApiError:
                # 空のまま保存し、次の取り込みでまた試す
                permalink = ""
        urls = extract_urls(text)
        self.repository.upsert_message(
            MessageRecord(
                message_ts=message_ts,
                thread_ts=self._optional_str(payload.get("thread_ts")),
                channel_id=channel,
                user_id=self._optional_str(payload.get("user")) or "unknown",
                text=text,
                normalized_text=normalize_text(text),
                permalink=permalink,
                has_url=bool(urls),
                extracted_urls=urls,
                created_at=self._resolve_created_at(payload, message_ts),
                tags=self.tag_service.infer_tags(text),
                kidzuki_flag=self.kidzuki_service.is_kidzuki(text),
                quotes=quotes,
                image_count=sum(str(item.get("mimetype", "")).startswith("image/") for item in payload.get("files") or []),
            )
        )
        return True

    @staticmethod
    def _extract_quotes(payload: dict[str, object]) -> list[dict[str, str]]:
        """転送した投稿と、リンク先の説明を取り出す。author は転送した投稿を書いた人の ID（リンクなら空）。"""
        quotes: list[dict[str, str]] = []
        for item in payload.get("attachments") or []:
            shared = bool(item.get("is_share") or item.get("is_msg_unfurl"))
            parts = [item.get("text")] if shared else [item.get("title"), item.get("text")]
            text = " ".join(" ".join(str(part) for part in parts if part).split()) or str(item.get("fallback") or "")
            if text:
                author = str(item.get("author_id") or "unknown") if shared else ""
                quotes.append({"author": author, "text": text[:QUOTE_LIMIT], "url": str(item.get("from_url") or "")})
        return quotes

    def _resolve_created_at(self, payload: dict[str, object], message_ts: str) -> datetime:
        raw = self._optional_str(payload.get("created_at"))
        if raw:
            try:
                return datetime.fromisoformat(raw)
            except ValueError:
                pass
        return self.slack_service.unix_ts_to_datetime(message_ts)

    @staticmethod
    def _optional_str(value: object) -> str | None:
        if isinstance(value, str):
            normalized = value.strip()
            return normalized or None
        return None
