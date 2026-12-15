from datetime import UTC, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from companion.config import Group, Routing, Settings, User
from companion.notifications import allowed_user, recipients
from companion.planning import InputError, energy_for, parse_amount, parse_deadline, suggestions

ZONE = ZoneInfo("Europe/Amsterdam")


def test_energy_formula_distinguishes_metered_and_stored():
    amount = parse_amount("30,0%")
    assert energy_for(amount, 26.8, 0) == (Decimal("8.04"), Decimal("8.04"))
    assert energy_for(amount, 26.8, 10) == (Decimal("8.04"), Decimal("8.93"))
    assert energy_for(parse_amount("8 kWh"), None, 10) == (None, Decimal("8.00"))
    with pytest.raises(InputError, match="capacity_required"):
        energy_for(amount, None, 0)


@pytest.mark.parametrize("value", ["-1", "0", "100.1", "nan", "Soc 30.5", "101%", "20 kW", "soC 33 kWh"])
def test_invalid_amount(value):
    with pytest.raises(InputError, match="invalid_amount"):
        parse_amount(value)


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("Vandaag 18:00", "2026-12-15T17:00:00+00:00"),
        ("Morgen 07:00", "2026-12-16T06:00:00+00:00"),
        ("Vrijdag 17:30", "2026-12-18T16:30:00+00:00"),
        ("Zondag 14:00", "2026-12-20T13:00:00+00:00"),
        ("18-12 08:30", "2026-12-18T07:30:00+00:00"),
        ("2026-12-16T07:00:00+01:00", "2026-12-16T06:00:00+00:00"),
    ],
)
def test_localized_deadlines(expression, expected):
    now = datetime(2026, 12, 15, 11, tzinfo=UTC)
    assert parse_deadline(expression, now, ZONE).isoformat() == expected


def test_dst_ambiguity_gap_and_absolute_offset():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    with pytest.raises(InputError, match="dst_deadline"):
        parse_deadline("2026-03-29 02:30", now, ZONE)
    with pytest.raises(InputError, match="dst_deadline"):
        parse_deadline("2026-10-25 02:30", now, ZONE)
    assert parse_deadline("2026-10-25T02:30:00+02:00", now, ZONE).hour == 0
    assert parse_deadline("2026-10-25T02:30:00+01:00", now, ZONE).hour == 1
    assert suggestions(("02:30", "03:30"), datetime(2026, 3, 28, tzinfo=UTC), ZONE)[0].day == 30


def test_groups_respect_quiet_hours_and_bound_mobile_accounts():
    target = "notify.mobile_app_alice"
    settings = Settings(
        groups={"family": Group(name="Family", users=["alice"], targets=[target])},
        users={
            "alice": User(
                name="Alice",
                targets=[target],
                ha_user_id="alice",
                quiet_from="22:00",
                quiet_until="07:00",
                actions=["solar"],
            )
        },
    )
    routing = [Routing(groups=["family"])]
    assert not recipients(settings, routing, "23:00")
    selection = recipients(settings, routing, "08:00")
    assert selection[target]["roles"] == {"solar": ["alice"]}
    assert allowed_user({"users": ["alice", None]}, "alice")
    assert not allowed_user({"users": ["alice", None]}, "bob")
