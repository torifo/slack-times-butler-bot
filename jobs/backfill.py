"""過去のまとめを作って保存する。Slack には何も送らず、Canvas には次の週次の更新で載る。

使い方: python -m jobs.backfill 2026-12-21
"""

from __future__ import annotations

import sys
from datetime import date, datetime, time, timedelta

from dependencies import get_digest_handler, get_history_service, get_settings
from services.business_calendar import JST, now_jst
from services.llm_service import LlmUnavailable


def main(first_day: date) -> None:
    now = now_jst()
    handler = get_digest_handler()
    monday = first_day - timedelta(days=first_day.weekday())
    first = handler.schedule.week(monday)
    # 週の範囲より少し前から始まる休み明けのまとめと、返信先の親の投稿も拾えるよう、1 週間前から取り直す
    since = datetime.combine(first.start_at.date() - timedelta(days=7), time(), JST)
    print("取り込んだ投稿:", get_history_service().sync_history(get_settings().source_channel, since))

    periods = handler.schedule.days_between(first.start_at, now)
    week = first
    while week.end_at <= now:
        periods.append(week)
        week = handler.schedule.week(week.end_at.date() + timedelta(days=1))
    for period in periods:
        try:
            digest = handler.digest_service.build(period, now)
        except LlmUnavailable:
            print(period.key, "失敗")
            continue
        print(period.key, digest.headline if digest else "投稿なし")


if __name__ == "__main__":
    main(date.fromisoformat(sys.argv[1]))
