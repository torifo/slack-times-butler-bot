from __future__ import annotations

from datetime import datetime

from services.business_calendar import is_business_day
from services.digest_schedule import ONE_DAY, DigestSchedule
from services.digest_service import DigestService
from services.llm_service import LlmUnavailable


class DigestHandler:
    """まとめの文を作る。まとめる投稿が無ければ None を返す。"""

    def __init__(self, digest_service: DigestService, schedule: DigestSchedule):
        self.digest_service = digest_service
        self.schedule = schedule

    def build_daily(self, base_time: datetime) -> str | None:
        day = base_time.date()
        if is_business_day(day):
            return self.digest_service.build_post(self.schedule.day(day), base_time)
        while not is_business_day(day):
            day += ONE_DAY
        return self.digest_service.build_post(self.schedule.offdays(day), base_time)

    def build_offdays(self, base_time: datetime) -> str | None:
        return self.digest_service.build_post(self.schedule.offdays(base_time.date()), base_time)

    def build_weekly(self, base_time: datetime) -> str | None:
        return self.digest_service.build_post(self.schedule.week(base_time.date()), base_time)

    def build_canvas(self, base_time: datetime) -> str | None:
        """今週の抜けているまとめを作り足してから、これまでの全部の週を 1 つの文書にする。"""
        week = self.schedule.week(base_time.date())
        for period in self.schedule.days_between(week.start_at, week.end_at):
            try:
                self.digest_service.build(period, base_time)
            except LlmUnavailable:
                continue
        return self.digest_service.format_canvas(base_time)
