from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlencode

from fastapi.testclient import TestClient

import dependencies
from models.message import MessageRecord
from repositories.message_repository import MessageRepository
from services.slack_service import SlackService
from settings import get_settings

SECRET = "test-signing-secret"
SOURCE = "C0SOURCE"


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
                created_at=datetime.now(UTC),
            )
        )

        from app import create_app

        self.client = TestClient(create_app())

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

    def command(self, text: str, channel: str = SOURCE, **kwargs):
        body = urlencode({"text": text, "channel_id": channel})
        return self.post("/slack/commands/times", body, "application/x-www-form-urlencoded", **kwargs)

    def event(self, event: dict, **kwargs):
        return self.post("/slack/events", json.dumps({"type": "event_callback", "event": event}), "application/json", **kwargs)

    def saved(self, text: str) -> int:
        return len(self.messages.search_messages(keywords=[text]))

    def test_command_answers_a_signed_request(self) -> None:
        response = self.command("search 投稿")

        self.assertEqual(200, response.status_code)
        self.assertIn("保存ずみの投稿", response.json()["text"])

    def test_requests_not_signed_by_slack_are_refused(self) -> None:
        message = {"type": "message", "channel": SOURCE, "ts": "2.0", "user": "U2", "text": "偽の投稿 https://example.com/a"}
        for kwargs in ({"secret": None}, {"secret": "wrong"}, {"age": 6 * 60}):
            with self.subTest(**kwargs):
                command = self.command("search", **kwargs)
                self.assertEqual(401, command.status_code)
                self.assertNotIn("保存ずみの投稿", command.text)
                self.assertEqual(401, self.event(message, **kwargs).status_code)

        self.assertEqual(0, self.saved("偽の投稿"))
        self.assertEqual([], self.posts)

    def test_command_from_another_channel_does_not_show_messages(self) -> None:
        for text in ("search 投稿", "digest today"):
            self.assertNotIn("投稿", self.command(text, channel="C0OTHER").json()["text"])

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

    def test_digest_command_answers_when_every_ai_fails(self) -> None:
        self.assertIn(
            self.command("digest week").json()["text"], ("まとめを作れませんでした", "まとめる投稿がまだありません")
        )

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


if __name__ == "__main__":
    unittest.main()
