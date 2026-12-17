
from __future__ import annotations

import calendar
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

SWEDISH_TIMEZONE_NAME = "Europe/Stockholm"
SWEDISH_TIMEZONE = ZoneInfo(SWEDISH_TIMEZONE_NAME)

_SWEDISH_WEEKDAYS: tuple[str, ...] = (
    "måndag",
    "tisdag",
    "onsdag",
    "torsdag",
    "fredag",
    "lördag",
    "söndag",
)

_SWEDISH_MONTHS: tuple[str, ...] = (
    "januari",
    "februari",
    "mars",
    "april",
    "maj",
    "juni",
    "juli",
    "augusti",
    "september",
    "oktober",
    "november",
    "december",
)


class NaiveDatetimeError(ValueError):
    def __init__(self) -> None:
        super().__init__("swedish_time requires timezone-aware datetimes")


def _require_aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise NaiveDatetimeError()
    return value


def to_swedish(instant: datetime) -> datetime:
    """The Swedish wall-clock reading of a UTC (or any aware) instant."""
    return _require_aware(instant).astimezone(SWEDISH_TIMEZONE)


def swedish_wall_clock_on_same_day(instant: datetime, wall_time: time) -> datetime:
    """The instant at ``wall_time`` Swedish wall clock, on the Swedish calendar
    day that ``instant`` falls on.

    ``fold=0`` resolves the ambiguous hour at the DST fall-back to the first
    occurrence; the send times this serves (12:00, 16:00) never fall inside
    the ambiguous or skipped hour, so the choice is a formality.
    """
    local_day = to_swedish(instant).date()
    return datetime.combine(local_day, wall_time, tzinfo=SWEDISH_TIMEZONE)


def format_swedish_clock(instant: datetime) -> str:
    """``18:00`` — the wall-clock time as a Swedish reader tells it."""
    local = to_swedish(instant)
    return f"{local.hour:02d}:{local.minute:02d}"


def format_swedish_weekday(instant: datetime) -> str:
    """Format the Swedish weekday in lowercase."""
    return _SWEDISH_WEEKDAYS[to_swedish(instant).weekday()]


def format_swedish_date(instant: datetime) -> str:
    """``11 augusti`` — a concrete date, never a relative one: an email can be
    read the day after it was sent."""
    local = to_swedish(instant)
    return f"{local.day} {_SWEDISH_MONTHS[local.month - 1]}"


def format_swedish_date_with_year(instant: datetime) -> str:
    """Include the year in Swedish dates that can lie far in the future."""
    local = to_swedish(instant)
    return f"{local.day} {_SWEDISH_MONTHS[local.month - 1]} {local.year}"


__all__ = [
    "SWEDISH_TIMEZONE",
    "SWEDISH_TIMEZONE_NAME",
    "NaiveDatetimeError",
    "add_swedish_calendar_months",
    "swedish_midnight_after",
    "format_swedish_clock",
    "format_swedish_date",
    "format_swedish_date_with_year",
    "format_swedish_weekday",
    "swedish_wall_clock_on_same_day",
    "to_swedish",
]


class BookingTimeError(ValueError):
    """A value cannot identify one allowed Swedish booking instant."""


def parse_booking_start(value: str) -> datetime:
    """Parse an explicit Swedish wall clock and offset, validating DST round-trip.

    The offset selects either occurrence of the repeated autumn hour. A skipped
    spring hour, naive time, UTC spelling of a different local time, is refused. No server/local timezone inference.
    """
    from datetime import timezone
    import re
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?\+(?:01|02):00", value
    ):
        raise BookingTimeError("practice_time_invalid")
    try:
        supplied = datetime.fromisoformat(value)
        local = to_swedish(supplied)
        if (local.replace(tzinfo=None) != supplied.replace(tzinfo=None)
                or local.utcoffset() != supplied.utcoffset()):
            raise BookingTimeError("practice_time_invalid")
        return supplied.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise BookingTimeError("practice_time_invalid") from None


def booking_local_components(instant: datetime) -> tuple[datetime, str, int]:
    local = to_swedish(instant)
    return (local.replace(tzinfo=None), SWEDISH_TIMEZONE_NAME,
            int(local.utcoffset().total_seconds() // 60))


def add_swedish_calendar_months(instant: datetime, months: int) -> date:
    if not isinstance(months, int) or months < 0:
        raise ValueError("calendar months must be a non-negative integer")
    local_day = to_swedish(instant).date()
    month_index = local_day.month - 1 + months
    year = local_day.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(local_day.day, last_day))


def swedish_midnight_after(day: date) -> datetime:
    """The instant of the Swedish midnight that opens the day after ``day``.

    ``fold=0`` is a formality: Swedish midnight never falls inside the DST change
    hours (02:00–03:00), so the instant is unambiguous in every month.
    """
    return datetime.combine(day + timedelta(days=1), time(0, 0), tzinfo=SWEDISH_TIMEZONE)


def format_booking_schedule(starts_at: datetime, ends_at: datetime) -> str:
    """An unambiguous Swedish projection, including offsets across DST changes."""
    start, end = to_swedish(starts_at), to_swedish(ends_at)
    return (f"{format_swedish_date_with_year(start)} kl. {format_swedish_clock(start)} "
            f"(UTC{start.strftime('%z')[:3]}:{start.strftime('%z')[3:]}) – "
            f"{format_swedish_clock(end)} "
            f"(UTC{end.strftime('%z')[:3]}:{end.strftime('%z')[3:]})")
