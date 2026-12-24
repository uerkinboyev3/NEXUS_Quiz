from calendar import monthrange
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo


TIMEZONE = ZoneInfo("Asia/Tashkent")


def _as_local_date(value: datetime) -> date:
    """Naive datetime UTC deb qabul qilinadi."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)

    return value.astimezone(TIMEZONE).date()


def _anchored_month_date(anchor: date, month_offset: int) -> date:
    """Asl anchor kunini saqlagan holda kerakli oy sanasini hisoblaydi."""
    month_index = anchor.year * 12 + anchor.month - 1 + month_offset
    year, month_zero_based = divmod(month_index, 12)
    month = month_zero_based + 1

    day = min(anchor.day, monthrange(year, month)[1])
    return date(year, month, day)


def _local_midnight_as_utc_naive(value: date) -> datetime:
    local_value = datetime.combine(value, time.min).replace(
        tzinfo=TIMEZONE
    )
    return local_value.astimezone(timezone.utc).replace(tzinfo=None)


def get_anchored_month_period(
    anchor_datetime: datetime,
    now: datetime,
) -> tuple[datetime, datetime]:
    """
    Anchor sanasiga bog'langan joriy oylik davrni qaytaradi.

    Boshlanish kiritiladi, tugash chegarasi kiritilmaydi.
    Masalan, 18-dekabr -> 18-yanvar 00:00 chegarasi.
    """
    anchor = _as_local_date(anchor_datetime)
    current = _as_local_date(now)

    if current < anchor:
        raise ValueError("Hisoblash vaqti anchor sanasidan oldin.")

    month_offset = (
        (current.year - anchor.year) * 12
        + current.month - anchor.month
    )

    period_start_date = _anchored_month_date(
        anchor, month_offset
    )

    if current < period_start_date:
        month_offset -= 1
        period_start_date = _anchored_month_date(
            anchor, month_offset
        )

    period_end_date = _anchored_month_date(
        anchor, month_offset + 1
    )

    return (
        _local_midnight_as_utc_naive(period_start_date),
        _local_midnight_as_utc_naive(period_end_date),
    )
