from __future__ import annotations

import json
import unittest
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx

from handlers.tag_handler import TagHandler
from handlers.digest_handler import DigestHandler
from jobs.daily_digest_job import run_daily_digest, run_offday_digest
from jobs.weekly_digest_job import run_weekly_digest
from models.digest import DigestResult
from models.message import MessageRecord
from repositories.digest_repository import DigestRepository
from repositories.message_repository import MessageRepository
from repositories.tag_repository import TagRepository
from repositories.url_summary_repository import UrlSummaryRepository
from services.business_calendar import is_business_day, is_last_business_day_of_week
from services.digest_schedule import DigestSchedule
from services.digest_service import DigestService
from services.history_service import HistoryService
from services.kidzuki_service import KidzukiService
from services.llm_service import LlmService, LlmUnavailable
from services.search_service import SearchService
from services.slack_service import SlackService
from services.tag_service import TagService
from services.url_summary_service import UrlSummaryService
from settings import Settings
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")


def jst(month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=JST)


class FakeSlack:
    """now までに書かれた投稿だけを返し、送った文と Canvas を覚えておく。"""

    def __init__(self, posts: list[dict]) -> None:
        self.payloads = posts
        self.now = jst(1, 1, 0)
        self.posts: list[tuple[str, str]] = []
        self.canvas = ""

    def fetch_channel_history(self, channel: str, oldest: datetime) -> list[dict]:
        return [
            item
            for item in self.payloads
            if oldest.timestamp() <= float(item["ts"]) <= self.now.timestamp()
            and (item.get("thread_ts") in (None, item["ts"]) or item.get("subtype") == "thread_broadcast")
        ]

    def get_permalink(self, channel: str, message_ts: str) -> str:
        return f"https://example.com/{message_ts}"

    unix_ts_to_datetime = staticmethod(SlackService.unix_ts_to_datetime)

    def post_message(self, channel: str, text: str, thread_ts: str | None = None) -> None:
        self.posts.append((channel, text))

    def replace_canvas(self, canvas_id: str, markdown: str) -> None:
        self.canvas = markdown


class EchoLlm(LlmService):
    """渡された投稿の本文を、そのまま項目にして返す。broken の間は失敗する。"""

    broken = False

    def build_digest(self, period, messages, parents=None) -> DigestResult:
        if self.broken:
            raise LlmUnavailable(period.key)
        return DigestResult(period.label, "見出し", [message.text for message in messages])


def payload(at: datetime, text: str, **extra) -> dict:
    return {"ts": f"{at.timestamp():.6f}", "text": text, "user": "U1", **extra}


def seed_message(repository: MessageRepository, message: MessageRecord) -> None:
    repository.initialize()
    repository.upsert_message(message)


class ServicesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.database_path = Path(self.temp_dir.name) / "test.sqlite3"

    def make_settings(self) -> Settings:
        return Settings(
            DATABASE_PATH=self.database_path,
            JAPAN_AI_API_KEY="",
            LLM_GATEWAY_URL="",
            LLM_GATEWAY_URL_BACKUP="",
            OWNER_USER_IDS="U1",
        )

    def test_search_service_filters_keyword_and_tag(self) -> None:
        repository = MessageRepository(self.database_path)
        seed_message(
            repository,
            MessageRecord(
                message_ts="1.0",
                thread_ts=None,
                channel_id="C1",
                user_id="U1",
                text="Python API の学びを整理した",
                normalized_text="python api の学びを整理した",
                permalink="https://example.com/1",
                has_url=False,
                extracted_urls=[],
                created_at=datetime(2026, 4, 15, 10, 0, 0),
                tags=["技術"],
                kidzuki_flag=True,
            ),
        )
        seed_message(
            repository,
            MessageRecord(
                message_ts="2.0",
                thread_ts=None,
                channel_id="C1",
                user_id="U1",
                text="営業フロー改善のメモ",
                normalized_text="営業フロー改善のメモ",
                permalink="https://example.com/2",
                has_url=False,
                extracted_urls=[],
                created_at=datetime(2026, 4, 15, 11, 0, 0),
                tags=["業務改善"],
                kidzuki_flag=False,
            ),
        )

        service = SearchService(repository)
        results = service.search(query="Python", tags=["技術"])

        self.assertEqual(1, len(results))
        self.assertEqual("1.0", results[0].message_ts)

    def test_search_service_can_collect_may_business_day_messages(self) -> None:
        repository = MessageRepository(self.database_path)
        for message_ts, text, created_at in (
            ("1.0", "5月1日の平日データ", datetime(2026, 5, 1, 9, 0, tzinfo=UTC)),
            ("2.0", "5月3日の休日データ", datetime(2026, 5, 3, 9, 0, tzinfo=UTC)),
            ("3.0", "5月6日の祝日データ", datetime(2026, 5, 6, 9, 0, tzinfo=UTC)),
            ("4.0", "5月7日の平日データ", datetime(2026, 5, 7, 9, 0, tzinfo=UTC)),
            ("5.0", "6月1日の月跨ぎデータ", datetime(2026, 6, 1, 9, 0, tzinfo=UTC)),
        ):
            seed_message(
                repository,
                MessageRecord(
                    message_ts=message_ts,
                    thread_ts=None,
                    channel_id="C1",
                    user_id="U1",
                    text=text,
                    normalized_text=text,
                    permalink=f"https://example.com/{message_ts}",
                    has_url=False,
                    extracted_urls=[],
                    created_at=created_at,
                    tags=[],
                    kidzuki_flag=False,
                ),
            )

        service = SearchService(repository)
        may_results = service.search(
            query="",
            start_date=datetime(2026, 5, 1, 0, 0, tzinfo=UTC),
            end_date=datetime(2026, 6, 1, 0, 0, tzinfo=UTC),
            limit=10,
        )

        may_business_day_results = [
            message for message in may_results if is_business_day(message.created_at.astimezone(ZoneInfo("Asia/Tokyo")).date())
        ]

        self.assertEqual(["4.0", "1.0"], [message.message_ts for message in may_business_day_results])

    def test_tag_handler_applies_thread_instruction(self) -> None:
        repository = MessageRepository(self.database_path)
        repository.initialize()
        repository.upsert_message(
            MessageRecord(
                message_ts="1.0",
                thread_ts=None,
                channel_id="C1",
                user_id="U1",
                text="API の調査",
                normalized_text="api の調査",
                permalink="https://example.com/1",
                has_url=False,
                extracted_urls=[],
                created_at=datetime(2026, 4, 15, 10, 0, 0),
                tags=["技術"],
                kidzuki_flag=False,
            )
        )

        handler = TagHandler(TagService(), TagRepository(self.database_path))
        updated = handler.apply_instruction("1.0", "tag: +法務 -技術")

        self.assertEqual(["法務"], updated)

    def test_url_summary_service_uses_cache(self) -> None:
        settings = self.make_settings()
        service = UrlSummaryService(UrlSummaryRepository(settings.database_path), LlmService(settings))
        service.repository.initialize()

        first = service.get_or_create("https://example.com", "Slack API の記事", explanation_level=2)
        second = service.get_or_create("https://example.com", "別文脈", explanation_level=2)

        self.assertEqual(first.summary, second.summary)
        self.assertEqual("エンジニア向け", second.audience_label)

    def test_business_calendar_skips_weekend_and_holiday(self) -> None:
        self.assertFalse(is_business_day(date(2026, 5, 10)))
        self.assertFalse(is_business_day(date(2026, 5, 6)))
        self.assertTrue(is_business_day(date(2026, 5, 7)))
        self.assertTrue(is_last_business_day_of_week(date(2026, 5, 8)))
        self.assertFalse(is_last_business_day_of_week(date(2026, 5, 7)))
        self.assertTrue(is_last_business_day_of_week(date(2026, 5, 1)))
        self.assertTrue(is_last_business_day_of_week(date(2026, 12, 31)))
        self.assertFalse(is_last_business_day_of_week(date(2027, 1, 1)))
        self.assertTrue(is_last_business_day_of_week(date(2026, 9, 18)))
        self.assertFalse(is_last_business_day_of_week(date(2026, 9, 21)))
        self.assertFalse(is_last_business_day_of_week(date(2026, 9, 22)))
        self.assertFalse(is_last_business_day_of_week(date(2026, 9, 23)))
        self.assertFalse(is_last_business_day_of_week(date(2026, 9, 24)))
        self.assertTrue(is_last_business_day_of_week(date(2026, 9, 25)))

    def test_slack_service_resolves_channel_id_from_multiple_shapes(self) -> None:
        self.assertEqual("C123", SlackService.resolve_channel_id({"channel": "C123"}))
        self.assertEqual("C234", SlackService.resolve_channel_id({"channel": {"id": "C234"}}))
        self.assertEqual("C345", SlackService.resolve_channel_id({"item": {"channel": "C345"}}))
        self.assertEqual(
            "C567",
            SlackService.resolve_channel_id({"authorizations": [{"channel_id": "C567"}]}),
        )
        self.assertEqual("C456", SlackService.resolve_channel_id({}, fallback="C456"))

    # --- まとめの範囲と投稿 ---

    def make_butler(self, posts: list[dict]):
        settings = self.make_settings()
        messages = MessageRepository(settings.database_path)
        messages.initialize()
        slack = FakeSlack(posts)
        llm = EchoLlm(settings)
        history = HistoryService(slack, messages, TagService(), KidzukiService())
        handler = DigestHandler(
            DigestService(messages, DigestRepository(settings.database_path), llm),
            DigestSchedule(daily=time(18, 30), offday=time(9, 0), weekly=time(19, 0)),
        )
        return slack, llm, history, handler, messages

    def run_jobs(self, slack: FakeSlack, history: HistoryService, handler: DigestHandler, first: date, last: date) -> None:
        common = (handler, history, slack, "C-src", ["C-lock", "C-times"])
        day = first
        while day <= last:
            for clock, job, module, args in (
                (time(9, 0), run_offday_digest, "daily", common),
                (time(18, 30), run_daily_digest, "daily", common),
                (time(19, 0), run_weekly_digest, "weekly", (*common, "F1")),
            ):
                slack.now = datetime.combine(day, clock, JST)
                since = slack.now - timedelta(days=10)
                sync = history.sync_history
                with (
                    patch(f"jobs.{module}_digest_job.now_jst", return_value=slack.now),
                    patch.object(history, "sync_history", lambda channel: sync(channel, since)),
                ):
                    job(*args)
            day += timedelta(days=1)

    def test_every_post_appears_once_in_the_daily_posts_and_in_the_canvas(self) -> None:
        # 夜・金曜の夜・週末・祝日・年末年始をまたいで、1 件ずつ書く
        posts = [payload(jst(12, 21, 0) + timedelta(hours=5 * step), f"投稿{step:03}") for step in range(80)]
        slack, _llm, history, handler, _messages = self.make_butler(posts)

        self.run_jobs(slack, history, handler, date(2026, 12, 21), date(2027, 1, 8))

        daily = "\n".join(text for channel, text in slack.posts if channel == "C-times" and "の週のまとめ" not in text)
        weekly = "\n".join(text for channel, text in slack.posts if channel == "C-times" and "の週のまとめ" in text)
        for item in posts:
            self.assertEqual(1, daily.count(item["text"]), item["text"])
            self.assertEqual(1, weekly.count(item["text"]), item["text"])
            self.assertEqual(2, slack.canvas.count(item["text"]), item["text"])
        self.assertEqual(
            [text for channel, text in slack.posts if channel == "C-lock"],
            [text for channel, text in slack.posts if channel == "C-times"],
        )

    def test_weekend_is_posted_on_monday_morning(self) -> None:
        slack, _llm, history, handler, _messages = self.make_butler(
            [payload(jst(12, 25, 22), "金曜の夜"), payload(jst(12, 26, 11), "土曜"), payload(jst(12, 28, 10), "月曜の朝")]
        )

        self.run_jobs(slack, history, handler, date(2026, 12, 26), date(2026, 12, 28))

        self.assertEqual(
            ["*12/26（土）〜12/27（日）のまとめ*\n見出し\n• 金曜の夜\n• 土曜", "*12/28（月）のまとめ*\n見出し\n• 月曜の朝"],
            [text for channel, text in slack.posts if channel == "C-times"],
        )

    def test_nothing_is_posted_when_the_owner_wrote_nothing(self) -> None:
        slack, _llm, history, handler, _messages = self.make_butler([payload(jst(12, 22, 12), "ほかの人の投稿", user="U2")])

        self.run_jobs(slack, history, handler, date(2026, 12, 22), date(2026, 12, 22))

        self.assertEqual([], slack.posts)

    def test_canvas_keeps_past_weeks_and_fills_a_failed_day(self) -> None:
        slack, llm, history, handler, _messages = self.make_butler(
            [payload(jst(12, 15, 12), "前の週"), payload(jst(12, 21, 12), "失敗した日"), payload(jst(12, 23, 12), "水曜")]
        )
        self.run_jobs(slack, history, handler, date(2026, 12, 14), date(2026, 12, 20))
        llm.broken = True
        self.run_jobs(slack, history, handler, date(2026, 12, 21), date(2026, 12, 21))
        llm.broken = False
        self.run_jobs(slack, history, handler, date(2026, 12, 22), date(2026, 12, 25))

        failures = [channel for channel, text in slack.posts if "作れませんでした" in text]
        self.assertEqual(["C-lock"], failures)
        self.assertLess(slack.canvas.index("## 2026年12月21日の週"), slack.canvas.index("## 2026年12月14日の週"))
        self.assertIn("### 12/21（月）\n\n**見出し**\n\n- 失敗した日\n", slack.canvas)
        self.assertIn("- 前の週", slack.canvas)
        self.assertFalse(slack.canvas.startswith("# "))

    def test_replies_stay_out_unless_also_sent_to_the_channel(self) -> None:
        parent = payload(jst(12, 22, 12), "親", reply_count=2)
        slack, _llm, history, handler, _messages = self.make_butler(
            [
                parent,
                payload(jst(12, 22, 13), "スレッドの中だけの話", thread_ts=parent["ts"]),
                payload(jst(12, 22, 14), "チャンネルにも出した返信", thread_ts=parent["ts"], subtype="thread_broadcast"),
                payload(jst(12, 23, 10), "次の日の返信", thread_ts=parent["ts"]),
            ]
        )
        slack.now = jst(12, 23, 18, 30)
        history.sync_history("C-src", jst(12, 20, 0))

        self.assertEqual(
            "*12/22（火）のまとめ*\n見出し\n• 親\n• チャンネルにも出した返信", handler.build_daily(jst(12, 22, 18, 30))
        )
        self.assertIsNone(handler.build_daily(jst(12, 23, 18, 30)))

    def test_canvas_ignores_digests_in_the_old_format(self) -> None:
        _slack, _llm, _history, handler, _messages = self.make_butler([])
        DigestRepository(self.database_path).save("daily:2026-12-21", DigestResult("old", "*2026-12-21 daily digest(#x)*\n— 古い"))

        self.assertIsNone(handler.build_canvas(jst(12, 25, 19)))

    def test_database_made_by_the_old_version_is_upgraded(self) -> None:
        repository = MessageRepository(self.database_path)
        with repository.connect() as connection:
            connection.executescript(
                """
                CREATE TABLE messages (message_ts TEXT PRIMARY KEY, thread_ts TEXT, channel_id TEXT NOT NULL,
                    user_id TEXT NOT NULL, text TEXT NOT NULL, normalized_text TEXT NOT NULL, permalink TEXT NOT NULL,
                    has_url INTEGER NOT NULL DEFAULT 0, extracted_urls TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL,
                    kidzuki_flag INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE digests (digest_key TEXT PRIMARY KEY, period_label TEXT NOT NULL, summary TEXT NOT NULL,
                    themes TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL);
                INSERT INTO messages VALUES ('1.0', NULL, 'C1', 'U1', '前からある投稿', '前からある投稿', 'p', 0, '[]',
                    '2026-12-21T01:00:00+00:00', 0);
                """
            )
        repository.initialize()

        self.assertEqual([], repository.search_messages(["前から"])[0].quotes)
        digests = DigestRepository(self.database_path)
        digests.save("day:2026-12-21", DigestResult("12/21（月）", "見出し", ["項目"]))
        self.assertEqual(["項目"], digests.get("day:2026-12-21").items)

    # --- 取り込み ---

    def test_sync_reads_quotes_and_skips_bots(self) -> None:
        shared = {"is_share": True, "author_id": "U2", "text": "転送の本文"}
        link = {"title": "記事の題", "text": "記事の説明"}
        slack, _llm, history, _handler, messages = self.make_butler(
            [
                payload(jst(12, 22, 12), "ふつうの投稿"),
                payload(jst(12, 22, 14), "", attachments=[shared, link], files=[{"mimetype": "image/png"}]),
                payload(jst(12, 22, 15), "まとめの投稿", bot_id="B1"),
                payload(jst(12, 22, 16), "参加しました", subtype="channel_join"),
            ]
        )
        slack.now = jst(12, 22, 18)
        history.sync_history("C-src", jst(12, 20, 0))

        saved = messages.list_messages_between(jst(12, 22, 0), jst(12, 23, 0))
        self.assertEqual(["ふつうの投稿", ""], [message.text for message in saved])
        self.assertEqual(
            [{"author": "U2", "text": "転送の本文"}, {"author": "", "text": "記事の題 記事の説明"}], saved[1].quotes
        )
        self.assertEqual(1, saved[1].image_count)

    def test_sync_forgets_deleted_posts_and_old_replies(self) -> None:
        old = payload(jst(12, 1, 12), "範囲より前の投稿")
        slack, _llm, history, _handler, messages = self.make_butler(
            [old, payload(jst(12, 21, 12), "消した投稿"), payload(jst(12, 21, 13), "残した投稿")]
        )
        slack.now = jst(12, 21, 18)
        history.sync_history("C-src", jst(11, 30, 0))
        # 前の版が取り込んだ、スレッドの中だけの返信
        messages.upsert_message(
            MessageRecord(
                message_ts="1.0", thread_ts=old["ts"], channel_id="C-src", user_id="U1", text="前の版の返信",
                normalized_text="前の版の返信", permalink="p", created_at=jst(12, 21, 14),
            )
        )
        slack.payloads = [item for item in slack.payloads if item["text"] != "消した投稿"]
        history.sync_history("C-src", jst(12, 20, 0))
        texts = [message.text for message in messages.list_messages_between(jst(12, 1, 0), jst(12, 22, 0))]
        self.assertEqual(["範囲より前の投稿", "残した投稿"], texts)

        slack.payloads = []
        history.sync_history("C-src", jst(12, 20, 0))
        self.assertEqual(2, len(messages.list_messages_between(jst(12, 1, 0), jst(12, 22, 0))))

    # --- AI の呼び出し ---

    def ask(self, answers: dict[str, object], messages: list[MessageRecord] | None = None):
        """answers は、モデル名（控えは "claude"）ごとの返事。数字なら、その HTTP 番号で失敗する。"""
        settings = Settings(
            DATABASE_PATH=self.database_path,
            JAPAN_AI_API_KEY="k",
            JAPAN_AI_USER_ID="me@example.com",
            JAPAN_AI_MODEL="first",
            JAPAN_AI_FALLBACK_MODEL="second",
            LLM_GATEWAY_URL="http://gateway.invalid",
            LLM_GATEWAY_URL_BACKUP="",
            OWNER_USER_IDS="U1,U9",
        )
        asked: list[str] = []

        def post(url: str, **kwargs) -> httpx.Response:
            name = kwargs["json"].get("model", "claude")
            asked.append(name)
            self.sent = kwargs
            answer = answers[name]
            request = httpx.Request("POST", url)
            if isinstance(answer, int):
                return httpx.Response(answer, request=request)
            body = {"text": answer} if name == "claude" else {"choices": [{"message": {"content": answer}}]}
            return httpx.Response(200, json=body, request=request)

        period = DigestSchedule(time(18, 30), time(9, 0), time(19, 0)).day(date(2026, 12, 22))
        messages = messages or [self.record("1.0", "U1", "本人の投稿"), self.record("2.0", "U2", "ほかの人の投稿")]
        with patch("services.llm_service.httpx.post", post):
            try:
                return LlmService(settings).build_digest(period, messages, {"0.5": "前の親"}), asked
            except LlmUnavailable:
                return None, asked

    @staticmethod
    def record(ts: str, user: str, text: str, **extra) -> MessageRecord:
        return MessageRecord(
            message_ts=ts, channel_id="C1", user_id=user, text=text, normalized_text=text, permalink="p",
            created_at=jst(12, 22, 12), **extra,
        )

    def test_japan_ai_comes_first_and_claude_last(self) -> None:
        good = json.dumps({"headline": "見出し", "items": []}, ensure_ascii=False)
        for answers, expected in (
            ({"first": good}, ["first"]),
            ({"first": 429, "second": good}, ["first", "second"]),
            ({"first": 403, "second": "JSON ではない返事", "claude": good}, ["first", "second", "claude"]),
        ):
            with self.subTest(expected=expected):
                digest, asked = self.ask(answers)
                self.assertEqual(expected, asked)
                self.assertEqual("見出し", digest.headline)

        digest, asked = self.ask({"first": 500, "second": "", "claude": 429})
        self.assertIsNone(digest)
        self.assertEqual(["first", "second", "claude"], asked)

    def test_lines_without_a_post_by_the_owner_are_dropped(self) -> None:
        answer = {
            "headline": "見出し",
            "items": [{"text": "本人の\n話。", "posts": [1]}, {"text": "ほかの人の話", "posts": [2]}, {"text": "作り話", "posts": [9]}],
        }
        digest, _asked = self.ask({"first": "```json\n" + json.dumps(answer, ensure_ascii=False) + "\n```"})

        self.assertEqual(["本人の 話"], digest.items)

    def test_prompt_tells_who_wrote_what_without_names(self) -> None:
        self.ask(
            {"first": json.dumps({"headline": "h"})},
            [
                self.record("1.0", "U9", "<@U2|山田> 行きます？ <https://example.com/a|記事> &amp; <@U1>", image_count=2),
                self.record("2.0", "U2", "行く", thread_ts="1.0"),
                self.record("3.0", "U1", "", thread_ts="0.5", quotes=[{"author": "U1", "text": "自分の投稿"}, {"author": "", "text": "題"}]),
            ],
        )
        posts = [json.loads(line) for line in self.sent["json"]["messages"][1]["content"].splitlines()]

        self.assertEqual("@ほかの人 行きます？ 記事 & @本人", posts[0]["本文"])
        self.assertEqual("2 枚（中身は見えない）", posts[0]["画像"])
        self.assertEqual("12/22（火） 12:00", posts[0]["時刻"])
        self.assertEqual(("ほかの人", 1), (posts[1]["書いた人"], posts[1]["返信先"]))
        self.assertEqual("前の親", posts[2]["返信先"])
        self.assertEqual(["本人の投稿：自分の投稿", "リンク先：題"], posts[2]["引用"])
        self.assertEqual({"userId": "me@example.com"}, self.sent["params"])
        self.assertNotIn("山田", self.sent["json"]["messages"][1]["content"])


if __name__ == "__main__":
    unittest.main()
