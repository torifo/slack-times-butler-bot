from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from models.digest import DigestResult
from repositories.message_repository import MessageRepository


class DigestRepository:
    def __init__(self, database_path: Path):
        self._repository = MessageRepository(database_path)

    def initialize(self) -> None:
        self._repository.initialize()

    def get(self, digest_key: str) -> DigestResult | None:
        with self._repository.connect() as connection:
            row = connection.execute("SELECT * FROM digests WHERE digest_key = ?", (digest_key,)).fetchone()
        return self._to_digest(row) if row else None

    def list_all(self) -> list[tuple[str, DigestResult]]:
        """いまの形で作ったまとめだけを返す（daily: / weekly: で始まる前の形の行は含めない）。"""
        with self._repository.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM digests WHERE substr(digest_key, 1, instr(digest_key, ':')) IN ('off:', 'day:', 'week:')"
            ).fetchall()
        return [(row["digest_key"], self._to_digest(row)) for row in rows]

    def save(self, digest_key: str, digest: DigestResult) -> None:
        with self._repository.connect() as connection:
            connection.execute(
                """
                INSERT INTO digests (digest_key, period_label, summary, items, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(digest_key) DO UPDATE SET
                    period_label = excluded.period_label,
                    summary = excluded.summary,
                    items = excluded.items,
                    created_at = excluded.created_at
                """,
                (
                    digest_key,
                    digest.period_label,
                    digest.headline,
                    json.dumps(digest.items, ensure_ascii=False),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

    @staticmethod
    def _to_digest(row: sqlite3.Row) -> DigestResult:
        return DigestResult(period_label=row["period_label"], headline=row["summary"], items=json.loads(row["items"]))
