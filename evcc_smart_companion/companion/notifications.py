from datetime import datetime
from zoneinfo import ZoneInfo

from .config import Routing, Settings, User

CHARGE_ACTION = "EVCCSC_"
SIMULATION_ACTION = "EVCCSC_SIM_"

TEXT = {
    "connected": ("{vehicle} aangesloten", "{vehicle} connected"),
    "how": ("Hoe wil je de auto opladen?", "How would you like to charge?"),
    "solar": ("Zonneladen", "Solar charging"),
    "smart": ("Slimladen", "Smart charging"),
    "direct": ("Direct laden", "Charge now"),
    "smart_title": ("{vehicle} · Slimladen", "{vehicle} · Smart charging"),
    "amount": ("Hoeveel procent wil je bijladen?", "What percentage would you like to add?"),
    "manual": ("Zelf invoeren", "Enter an amount"),
    "manual_hint": ("Bijvoorbeeld 30, 8 kWh of SoC 80", "For example 30, 8 kWh or SoC 80"),
    "deadline": ("Wanneer moet de auto klaar zijn?", "When should the car be ready?"),
    "other_time": ("Ander tijdstip", "Another time"),
    "time_hint": ("Bijvoorbeeld morgen 07:00 of vrijdag 17:30", "For example tomorrow 07:00 or Friday 17:30"),
    "percent_title": ("{vehicle} · {value}% bijladen", "{vehicle} · Add {value}%"),
    "energy_title": ("{vehicle} · {value} kWh bijladen", "{vehicle} · Add {value} kWh"),
    "soc_title": ("{vehicle} · Naar {value}% SoC", "{vehicle} · Target {value}% SoC"),
    "plan_created": ("Laadplan ingesteld", "Charging plan set"),
    "plan_updated": ("Laadplan gewijzigd", "Charging plan updated"),
    "plan_cancelled": ("Laadplan geannuleerd", "Charging plan cancelled"),
    "mode_changed": ("Laadmodus gewijzigd", "Charge mode changed"),
    "change": ("Wijzigen", "Edit"),
    "cancel": ("Annuleren", "Cancel plan"),
    "open": ("Open EVCC", "Open EVCC"),
    "ready": ("Gereed om {time}", "Ready at {time}"),
    "metered": ("{value} kWh aan de laadpaal", "{value} kWh at the charge point"),
    "stored": ("{value} kWh in de accu", "{value} kWh stored in the battery"),
    "dry_run": ("Testmodus. EVCC-opdracht gesimuleerd.", "Dry run. EVCC command simulated."),
    "unknown": ("Onbekend voertuig", "Unknown vehicle"),
    "error": ("Laadactie niet uitgevoerd", "Charging action failed"),
    "input_error": ("Controleer je invoer", "Check your entry"),
    "invalid_amount": (
        "Gebruik 0–100% (groter dan 0), 8 kWh of een heel SoC-doel zoals SoC 80.",
        "Use a percentage above 0 up to 100, 8 kWh or a whole target such as SoC 80.",
    ),
    "invalid_deadline": (
        "Voer een datum en tijd in, bijvoorbeeld morgen 07:00.",
        "Enter a date and time, for example tomorrow 07:00.",
    ),
    "future_deadline": (
        "Kies een tijdstip in de komende 366 dagen.",
        "Choose a future time within 366 days.",
    ),
    "dst_deadline": (
        "Dit lokale tijdstip bestaat niet of komt dubbel voor. Gebruik een ISO-tijd met offset.",
        "This local time is skipped or duplicated. Use an ISO time with an offset.",
    ),
    "capacity_required": (
        "Stel een accucapaciteit in of voer kWh in.",
        "Set the battery capacity or enter kWh.",
    ),
    "energy_unsupported": (
        "EVCC of het voertuigprofiel ondersteunt hier geen energiedoel.",
        "EVCC or the vehicle profile does not support an energy goal here.",
    ),
    "soc_unsupported": (
        "Voor een SoC-doel is een bekende SoC en een geschikt voertuigprofiel nodig.",
        "A SoC goal requires a known SoC and a compatible vehicle profile.",
    ),
    "soc_too_low": ("Kies een doel boven de bekende SoC.", "Choose a target above the known SoC."),
    "connection_changed": ("Voertuig of laadpunt is gewijzigd.", "The vehicle or charge point has changed."),
    "existing_plan": ("Er is al een ander laadplan in EVCC.", "EVCC already has another charging plan."),
    "plan_changed": ("Het laadplan is intussen gewijzigd in EVCC.", "The charging plan has changed in EVCC."),
    "not_verified": (
        "EVCC kon de opdracht niet bevestigen. Controleer het laadpunt in EVCC.",
        "EVCC did not confirm the command. Check the charge point in EVCC.",
    ),
    "version_unsupported": ("Deze EVCC-versie is alleen-lezen.", "This EVCC version is read-only."),
    "mode_unsupported": ("Laden via dit laadpunt is hier niet beschikbaar.", "Charging is unavailable here."),
    "deadline_warning": (
        "Het laadvermogen lijkt onvoldoende voor deze deadline.",
        "Available charging power may be insufficient for this deadline.",
    ),
    "continue": ("Toch instellen", "Set anyway"),
    "interactive_test_title": ("EVCC Smart Companion · Knoppentest", "EVCC Smart Companion · Action test"),
    "interactive_test_message": (
        "Tik op een keuze om de terugkoppeling naar EVCC Smart Companion te testen.",
        "Tap a choice to test the response in EVCC Smart Companion.",
    ),
    "interactive_test_a": ("Keuze A", "Choice A"),
    "interactive_test_b": ("Keuze B", "Choice B"),
    "simulation_title": ("Test · {title}", "Test · {title}"),
    "example_vehicle": ("Voorbeeldauto", "Example car"),
}


def translate(locale: str, key: str, **values) -> str:
    translations = TEXT.get(key, TEXT["not_verified"])
    return translations[locale == "en"].format(**values)


def local_deadline(value: datetime, zone: ZoneInfo, locale: str) -> str:
    local = value.astimezone(zone)
    return local.strftime("%Y-%m-%d %H:%M %Z" if locale == "en" else "%d-%m %H:%M %Z")


def is_quiet(user: User, clock: str) -> bool:
    start, end = user.quiet_from, user.quiet_until
    if not start or not end or start == end:
        return False
    return start <= clock < end if start < end else clock >= start or clock < end


def recipients(settings: Settings, routing: list[Routing], clock: str) -> dict:
    user_ids = set()
    group_targets = set()
    for route in routing:
        user_ids.update(route.users)
        for group_id in route.groups:
            group = settings.groups.get(group_id)
            if group:
                user_ids.update(group.users)
                group_targets.update(group.targets)
    # A group target mapped to people inherits their locale, quiet hours and action restrictions.
    owners = {target for user in settings.users.values() for target in user.targets}
    user_ids.update(key for key, user in settings.users.items() if group_targets.intersection(user.targets))
    result: dict[str, dict] = {}
    for key in sorted(user_ids):
        user = settings.users.get(key)
        if not user or not user.enabled or is_quiet(user, clock):
            continue
        selected = (
            set(user.targets)
            if any(
                key in route.users
                or any(
                    group_id in settings.groups and key in settings.groups[group_id].users
                    for group_id in route.groups
                )
                for route in routing
            )
            else group_targets.intersection(user.targets)
        )
        for target in sorted(selected):
            item = result.setdefault(target, {"locale": user.language, "roles": {}})
            for action in user.actions:
                item["roles"].setdefault(action, [])
                if user.ha_user_id not in item["roles"][action]:
                    item["roles"][action].append(user.ha_user_id)
    for target in sorted(group_targets - owners):
        result[target] = {
            "locale": settings.language,
            "roles": {role: [None] for role in ("solar", "direct", "plan", "cancel")},
        }
    return result


def allowed_user(action: dict, user_id: str | None) -> bool:
    identities = action["users"]
    bound = {identity for identity in identities if identity is not None}
    if bound:
        return user_id in bound
    return None in identities


def button(token: str, title: str, text_hint: str | None = None, *, prefix: str = CHARGE_ACTION) -> dict:
    result = {"action": f"{prefix}{token}", "title": title, "authenticationRequired": True}
    if text_hint:
        result.update(behavior="textInput", textInputButtonTitle=title, textInputPlaceholder=text_hint)
    return result
