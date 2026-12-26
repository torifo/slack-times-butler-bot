from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from services.business_calendar import JST, is_business_day, is_last_business_day_of_week

ONE_DAY = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class DigestPeriod:
    key: str
    label: str
    start_at: datetime
    end_at: datetime


def cron_time(cron: str) -> time:
    minute, hour, *_ = cron.split()
    return time(int(hour), int(minute))


def is_first_business_day(day: date) -> bool:
    """休みの次の営業日か（ふつうは月曜）。"""
    return is_business_day(day) and not is_business_day(day - ONE_DAY)


def day_label(day: date) -> str:
    return f"{day.month}/{day.day}（{'月火水木金土日'[day.weekday()]}）"


class DigestSchedule:
    """まとめの範囲を「前回のまとめから今回まで」で決める。範囲どうしに、すき間も重なりも作らない。"""

    def __init__(self, daily: time, offday: time, weekly: time):
        self.daily = daily
        self.offday = offday
        self.weekly = weekly

    def day(self, day: date) -> DigestPeriod:
        """営業日の夕方のまとめ。"""
        if is_first_business_day(day):
            start_at = self._at(day, self.offday)
        else:
            start_at = self._at(day - ONE_DAY, self.daily)
        return DigestPeriod(f"day:{day}", day_label(day), start_at, self._at(day, self.daily))

    def offdays(self, day: date) -> DigestPeriod:
        """休み明けの朝のまとめ。day は休みの次の営業日。"""
        previous = self._previous(day, is_business_day)
        first, last = previous + ONE_DAY, day - ONE_DAY
        label = day_label(first) if first == last else f"{day_label(first)}〜{day_label(last)}"
        return DigestPeriod(f"off:{day}", label, self._at(previous, self.daily), self._at(day, self.offday))

    def week(self, day: date) -> DigestPeriod:
        """day を含む週の、最後の営業日のまとめ。"""
        closing = day
        while not is_last_business_day_of_week(closing):
            closing += ONE_DAY
        previous = self._previous(closing, is_last_business_day_of_week)
        monday = closing - timedelta(days=closing.weekday())
        return DigestPeriod(
            f"week:{closing}",
            f"{monday.month}/{monday.day}〜{closing.month}/{closing.day} の週",
            self._at(previous, self.weekly),
            self._at(closing, self.weekly),
        )

    def days_between(self, start_at: datetime, end_at: datetime) -> list[DigestPeriod]:
        """この間に出すはずだった、休み明けと夕方のまとめ。"""
        periods: list[DigestPeriod] = []
        day = start_at.date()
        while day <= end_at.date():
            if is_first_business_day(day):
                periods.append(self.offdays(day))
            if is_business_day(day):
                periods.append(self.day(day))
            day += ONE_DAY
        return [period for period in periods if start_at < period.end_at <= end_at]

    @staticmethod
    def _at(day: date, clock: time) -> datetime:
        return datetime.combine(day, clock, JST)

    @staticmethod
    def _previous(day: date, matches: Callable[[date], bool]) -> date:
        day -= ONE_DAY
        while not matches(day):
            day -= ONE_DAY
        return day
