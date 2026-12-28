from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from slack_bolt import BoltRequest
from slack_sdk import WebClient
from slack_sdk.webhook import WebhookClient

import dependencies
from handlers.times_command import USAGE, create_bolt_app, handle_times_command
from models.digest import DigestResult
from models.message import MessageRecord
from repositories.message_repository import MessageRepository
from services.business_calendar import JST
from services.llm_service import LlmService
from services.slack_service import SlackService
from settings import get_settings

SECRET = "test-signing-secret"
SOURCE = "C0SOURCE"
SUNDAY = datetime(2026, 12, 27, 15, tzinfo=JST)


def post_at(day: int, hour: int, text: str) -> dict:
    at = SUNDAY.replace(day=day, hour=hour)
    return {"ts": str(at.timestamp()), "user": "U1", "text": text}


def echo(period, messages, parents):
    return DigestResult(period.label, "見出し", [message.text for message in messages])


class SlackRequestsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.database_path = Path(self.temp_dir.name) / "test.sqlite3"
        env = patch.dict(
            os.environ,
            {
                "SLACK_SIGNING_SECRET": SECRET,
                "SLACK_BOT_TOKEN": "",
                "SLACK_APP_TOKEN": "",
                "OWNER_USER_IDS": "U1,U9",
                "SOURCE_CHANNEL": SOURCE,
                "POST_TARGET_CHANNEL": "C0POST, C0SOURCE",
                "DATABASE_PATH": str(self.database_path),
                "LLM_GATEWAY_URL": "",
                "LLM_GATEWAY_URL_BACKUP": "",
                "JAPAN_AI_API_KEY": "",
            },
        )
        env.start()
        self.addCleanup(env.stop)
        self.clear_caches()
        self.addCleanup(self.clear_caches)

        self.posts: list[tuple[str, str]] = []
        post = patch.object(
            SlackService, "post_message", lambda _self, channel, text, thread_ts=None: self.posts.append((channel, text))
        )
        post.start()
        self.addCleanup(post.stop)

        self.messages = MessageRepository(self.database_path)
        self.messages.initialize()
        self.messages.upsert_message(
            MessageRecord(
                message_ts="1.0",
                channel_id=SOURCE,
                user_id="U1",
                text="保存ずみの投稿",
                normalized_text="保存ずみの投稿",
                permalink="https://example.com/1",
                created_at=SUNDAY.replace(day=10),
            )
        )

        from app import create_app

        self.client = TestClient(create_app())
        self.fetch = self.enterContext(patch.object(SlackService, "fetch_channel_history", return_value=[]))

    @staticmethod
    def clear_caches() -> None:
        get_settings.cache_clear()
        for value in vars(dependencies).values():
            if hasattr(value, "cache_clear"):
                value.cache_clear()

    def post(self, path: str, body: str, content_type: str, *, secret: str | None = SECRET, age: int = 0):
        headers = {"Content-Type": content_type}
        if secret is not None:
            timestamp = str(int(time.time()) - age)
            digest = hmac.new(secret.encode(), f"v0:{timestamp}:{body}".encode(), hashlib.sha256).hexdigest()
            headers |= {"X-Slack-Request-Timestamp": timestamp, "X-Slack-Signature": f"v0={digest}"}
        return self.client.post(path, content=body.encode(), headers=headers)

    def command(self, text: str, channel: str = SOURCE, user: str = "U1", now: datetime = SUNDAY) -> tuple[str, str | None]:
        ack, respond = Mock(), Mock()
        with patch("handlers.times_command.now_jst", return_value=now):
            handle_times_command({"text": text, "channel_id": channel, "user_id": user}, ack, respond)
        ack.assert_called_once()
        self.assertEqual("ephemeral", ack.call_args.kwargs["response_type"])
        if respond.called:
            respond.assert_called_once()
            self.assertEqual("ephemeral", respond.call_args.kwargs["response_type"])
            return ack.call_args.args[0], respond.call_args.args[0]
        return ack.call_args.args[0], None

    def event(self, event: dict, **kwargs):
        return self.post("/slack/events", json.dumps({"type": "event_callback", "event": event}), "application/json", **kwargs)

    def saved(self, text: str) -> int:
        return len(self.messages.search_messages(keywords=[text]))

    def test_only_the_owner_in_a_configured_channel_can_read_posts(self) -> None:
        for text in ("search 投稿", "digest today"):
            for user in ("U2", ""):
                self.assertEqual(
                    ("`/times` は、このチャンネルの持ち主だけが使えます", None),
                    self.command(text, "C0POST", user),
                )
            self.assertEqual(
                ("`/times` は、times のチャンネルと、まとめを投稿するチャンネルの中でだけ使えます", None),
                self.command(text, "C0OTHER"),
            )
        self.fetch.assert_not_called()
        self.assertIn("保存ずみの投稿", self.command("search 投稿", "C0POST", "U9")[1])

    def test_empty_owner_list_allows_everyone(self) -> None:
        get_settings().owner_user_ids = ""
        self.assertIn("保存ずみの投稿", self.command("search 投稿", user="U2")[1])

    def test_usage_does_not_fetch_posts(self) -> None:
        for text in ("", "search  ", "searchxxx 投稿", "digest todayy", "digest week x", "sync", "syncxxx"):
            self.assertEqual((USAGE, None), self.command(text))
        self.fetch.assert_not_called()

    def test_search_fetches_new_posts_before_matching_all_words(self) -> None:
        self.fetch.return_value = [post_at(27, 7, "API 設計"), post_at(27, 8, "API の調査")]
        ack, result = self.command(" SEARCH  設計 api ")
        self.assertEqual("探しています", ack)
        self.assertIn("1 件見つかりました\n• 12/27（日） API 設計", result)
        self.assertEqual(SOURCE, self.fetch.call_args.kwargs["channel"])

    def test_today_includes_monday_before_work_and_is_not_saved(self) -> None:
        self.fetch.return_value = [post_at(27, 23, "前日"), post_at(28, 7, "早朝"), post_at(28, 9, "後の投稿")]
        with patch.object(LlmService, "build_digest", side_effect=echo):
            ack, result = self.command("Digest   TODAY", now=SUNDAY.replace(day=28, hour=8))
        self.assertEqual("まとめを作っています。30 秒ほどかかることがあります", ack)
        self.assertEqual("*12/28（月）のまとめ*\n見出し\n• 早朝", result)
        with self.messages.connect() as db:
            self.assertEqual(0, db.execute("SELECT count(*) FROM digests").fetchone()[0])

    def test_today_after_the_scheduled_post_uses_fresh_posts_and_leaves_it_intact(self) -> None:
        digests = dependencies.get_digest_repository()
        saved = DigestResult("12/28（月）", "夕方のまとめ", ["昼"])
        digests.save("day:2026-12-28", saved)
        self.fetch.return_value = [post_at(28, 12, "昼"), post_at(28, 19, "夜")]
        with patch.object(LlmService, "build_digest", side_effect=echo):
            _, result = self.command("digest today", now=SUNDAY.replace(day=28, hour=20))
        self.assertEqual("*12/28（月）のまとめ*\n見出し\n• 昼\n• 夜", result)
        self.assertEqual([("day:2026-12-28", saved)], digests.list_all())

    def test_sunday_week_starts_at_midnight_on_monday(self) -> None:
        self.fetch.return_value = [post_at(20, 23, "先週"), post_at(21, 0, "週の始め"), post_at(27, 14, "今日")]
        with patch.object(LlmService, "build_digest", side_effect=echo):
            _, result = self.command("digest week")
        self.assertEqual("*12/21（月）から今までのまとめ*\n見出し\n• 週の始め\n• 今日", result)
        with self.messages.connect() as db:
            self.assertEqual(0, db.execute("SELECT count(*) FROM digests").fetchone()[0])

    def test_digest_distinguishes_no_posts_from_ai_failure(self) -> None:
        self.assertEqual("まとめる投稿がまだありません", self.command("digest today")[1])
        self.fetch.return_value = [post_at(27, 7, "今日の投稿")]
        self.assertEqual("まとめを作れませんでした。少し待ってから、もう一度試してください", self.command("digest today")[1])

    def test_exception_after_ack_still_gets_a_reply(self) -> None:
        self.fetch.side_effect = TimeoutError()
        with self.assertLogs("handlers.times_command", level="ERROR"):
            ack, result = self.command("search 設計")
        self.assertEqual("探しています", ack)
        self.assertEqual("うまくいきませんでした。少し待ってから、もう一度試してください", result)

    def test_bolt_ack_arrives_before_fetch_finishes_then_responds(self) -> None:
        release, sent = Event(), Event()

        def wait_for_ack(**kwargs):
            release.wait(5)
            return []

        self.fetch.side_effect = wait_for_ack
        auth = Mock(headers={})
        auth.get.side_effect = {"team_id": "T1", "user_id": "UBOT", "bot_id": "B1"}.get
        request = BoltRequest(mode="socket_mode", body={
            "command": "/times", "team_id": "T1", "channel_id": SOURCE, "user_id": "U1",
            "text": "search 投稿", "response_url": "https://example.invalid/reply",
        })
        with (
            patch.object(WebClient, "auth_test", return_value=auth),
            patch.object(WebhookClient, "send_dict", side_effect=lambda body: sent.set()) as send,
        ):
            app = create_bolt_app("xoxb-test")
            try:
                start = time.monotonic()
                response = app.dispatch(request)
                self.assertLess(time.monotonic() - start, 3)
                self.assertEqual(200, response.status)
                self.assertEqual({"text": "探しています", "response_type": "ephemeral"}, json.loads(response.body))
                send.assert_not_called()
            finally:
                release.set()
            self.assertTrue(sent.wait(2))
            self.assertEqual("ephemeral", send.call_args.args[0]["response_type"])
            self.assertIn("保存ずみの投稿", send.call_args.args[0]["text"])

    def test_socket_mode_is_optional_and_does_not_stop_scheduled_posts(self) -> None:
        from app import create_app

        with patch("app.SocketModeHandler") as handler, patch("app.create_bolt_app") as bolt:
            with self.client:
                self.assertEqual(404, self.client.post("/slack/commands/times").status_code)
            bolt.assert_not_called()
            get_settings().slack_app_token = "test"
            with TestClient(create_app()):
                handler.return_value.connect.assert_called_once()
                handler.return_value.close.assert_not_called()
            handler.return_value.close.assert_called_once()
            handler.return_value.connect.side_effect = OSError()
            with self.assertLogs("app", level="ERROR"), patch("app.BackgroundScheduler") as scheduler:
                scheduler.return_value.running = False
                with TestClient(create_app()) as client:
                    scheduler.return_value.start.assert_called_once()
                    self.assertEqual({"status": "ok"}, client.get("/health").json())

    def test_requests_not_signed_by_slack_are_refused(self) -> None:
        message = {"type": "message", "channel": SOURCE, "ts": "2.0", "user": "U2", "text": "偽の投稿 https://example.com/a"}
        for kwargs in ({"secret": None}, {"secret": "wrong"}, {"age": 6 * 60}):
            with self.subTest(**kwargs):
                self.assertEqual(401, self.event(message, **kwargs).status_code)

        self.assertEqual(0, self.saved("偽の投稿"))
        self.assertEqual([], self.posts)

    def test_events_from_another_channel_are_ignored(self) -> None:
        self.event({"type": "message", "channel": "C0OTHER", "ts": "3.0", "user": "U3", "text": "よその話 https://example.com/b"})
        self.event({"type": "member_joined_channel", "channel": "C0OTHER", "user": "U3"})

        self.assertEqual(0, self.saved("よその話"))
        self.assertEqual([], self.posts)

    def test_message_event_is_saved_and_answered(self) -> None:
        response = self.event({"type": "message", "channel": SOURCE, "ts": "4.0", "user": "U1", "text": "読んだ https://example.com/c"})

        self.assertEqual({"status": "accepted"}, response.json())
        self.assertEqual(1, self.saved("読んだ"))
        self.assertEqual([SOURCE], [channel for channel, _text in self.posts])

    def test_url_verification_returns_the_challenge(self) -> None:
        body = json.dumps({"type": "url_verification", "challenge": "abc"})
        response = self.post("/slack/events", body, "application/json")

        self.assertEqual({"challenge": "abc"}, response.json())

    def test_app_does_not_start_without_a_signing_secret(self) -> None:
        from app import create_app

        for value in ("", "  "):
            with self.subTest(value=value), patch.dict(os.environ, {"SLACK_SIGNING_SECRET": value}):
                get_settings.cache_clear()
                with self.assertRaises(RuntimeError):
                    create_app()

    def test_api_schema_is_not_served(self) -> None:
        for path in ("/openapi.json", "/docs", "/redoc"):
            self.assertEqual(404, self.client.get(path).status_code)


class SlackPostTestCase(unittest.TestCase):
    def test_post_message_does_not_notify_the_whole_channel(self) -> None:
        sent: list[dict] = []

        class FakeClient:
            def chat_postMessage(self, **kwargs) -> None:
                sent.append(kwargs)

        service = SlackService(bot_token="")
        service.client = FakeClient()
        service.post_message(channel=SOURCE, text="<!channel> <!here> <!subteam^S1> <@U1> さん")

        self.assertEqual("&lt;!channel> &lt;!here> &lt;!subteam^S1> <@U1> さん", sent[0]["text"])
        # まとめに付けたリンクの中身を、投稿の下に広げない
        self.assertEqual((False, False), (sent[0]["unfurl_links"], sent[0]["unfurl_media"]))


if __name__ == "__main__":
    unittest.main()
