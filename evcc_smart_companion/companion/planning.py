import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel

DAYS = (
    ("maandag", "monday"),
    ("dinsdag", "tuesday"),
    ("woensdag", "wednesday"),
    ("donderdag", "thursday"),
    ("vrijdag", "friday"),
    ("zaterdag", "saturday"),
    ("zondag", "sunday"),
)


class InputError(ValueError):
    """A stable error code that can be translated by each client."""


class Amount(BaseModel):
    kind: Literal["percent", "energy", "soc"]
    value: Decimal


def parse_amount(text: str) -> Amount:
    match = re.fullmatch(
        r"(?:(soc)\s+|\+\s*)?([0-9]{1,4}(?:[.,][0-9]{1,3})?)\s*(%|kwh)?", text.strip().lower()
    )
    if not match:
        raise InputError("invalid_amount")
    soc, number, unit = match.groups()
    value = Decimal(number.replace(",", "."))
    if soc:
        if unit == "kwh" or not 1 <= value <= 100 or value != value.to_integral_value():
            raise InputError("invalid_amount")
        return Amount(kind="soc", value=value)
    if unit == "kwh":
        if not Decimal("0.01") <= value <= 1000:
            raise InputError("invalid_amount")
        return Amount(kind="energy", value=value)
    if not 0 < value <= 100:
        raise InputError("invalid_amount")
    return Amount(kind="percent", value=value)


def energy_for(
    amount: Amount, capacity_kwh: float | None, loss_percent: float
) -> tuple[Decimal | None, Decimal]:
    if amount.kind == "energy":
        # Explicit kWh is measured at the charge point.
        return None, amount.value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if amount.kind != "percent" or capacity_kwh is None:
        raise InputError("capacity_required")
    stored = Decimal(str(capacity_kwh)) * amount.value / 100
    metered = (stored / (1 - Decimal(str(loss_percent)) / 100)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if not Decimal("0.01") <= metered <= 1000:
        raise InputError("invalid_amount")
    return stored, metered


def wall_time(day: date, clock: time, zone: ZoneInfo) -> datetime:
    naive = datetime.combine(day, clock)
    candidates = {
        naive.replace(tzinfo=zone, fold=fold).astimezone(UTC)
        for fold in (0, 1)
        if naive.replace(tzinfo=zone, fold=fold).astimezone(UTC).astimezone(zone).replace(tzinfo=None)
        == naive
    }
    if len(candidates) != 1:
        raise InputError("dst_deadline")
    return candidates.pop()


def parse_deadline(text: str, now: datetime, zone: ZoneInfo) -> datetime:
    text = " ".join(text.strip().lower().split())
    today = now.astimezone(zone).date()
    now = now.astimezone(UTC)
    try:
        if re.fullmatch(
            r"\d{4}-\d{2}-\d{2}[t ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:z|[+-]\d{2}:\d{2})?", text
        ):
            iso = datetime.fromisoformat(text.upper())
            result = iso.astimezone(UTC) if iso.tzinfo else wall_time(iso.date(), iso.time(), zone)
        else:
            day_text, clock_text = text.rsplit(" ", 1)
            if not re.fullmatch(r"\d{1,2}:\d{2}", clock_text):
                raise ValueError
            hour, minute = map(int, clock_text.split(":"))
            clock = time(hour, minute)
            labels = {
                "vandaag": 0,
                "today": 0,
                "morgen": 1,
                "tomorrow": 1,
                "overmorgen": 2,
                "day after tomorrow": 2,
            }
            if day_text in labels:
                day = today + timedelta(days=labels[day_text])
            elif re.fullmatch(r"\d{1,2}-\d{1,2}", day_text):
                day_number, month = map(int, day_text.split("-"))
                year = today.year + ((month, day_number) < (today.month, today.day))
                day = date(year, month, day_number)
            else:
                weekday = next((index for index, names in enumerate(DAYS) if day_text in names), None)
                if weekday is None:
                    raise ValueError
                day = today + timedelta(days=(weekday - today.weekday()) % 7)
                if day == today and now.astimezone(zone).time() >= clock:
                    day += timedelta(days=7)
            result = wall_time(day, clock, zone)
    except InputError:
        raise
    except (ValueError, OverflowError):
        raise InputError("invalid_deadline") from None
    if not now < result <= now + timedelta(days=366):
        raise InputError("future_deadline")
    return result.replace(microsecond=0)


def suggestions(clocks: tuple[str, str], now: datetime, zone: ZoneInfo) -> list[datetime]:
    tomorrow = now.astimezone(zone).date() + timedelta(days=1)
    result = []
    for index, clock in enumerate(clocks):
        day = tomorrow + timedelta(days=index if clocks[0] == clocks[1] else 0)
        for days in range(3):
            try:
                candidate = wall_time(day + timedelta(days=days), time.fromisoformat(clock), zone)
            except InputError:
                continue
            if candidate not in result:
                result.append(candidate)
                break
    return result
