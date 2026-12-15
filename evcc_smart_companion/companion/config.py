from typing import Annotated, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Key = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_.:-]{1,100}$")]
Target = Annotated[str, StringConstraints(pattern=r"^notify[.]mobile_app_[a-z0-9_]{1,110}$")]
TimeText = Annotated[str, StringConstraints(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]
Percent = Annotated[float, Field(gt=0, le=100)]
Locale = Literal["nl", "en"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Connection(Model):
    url: str = Field("", max_length=400)
    browser_url: str = Field("", max_length=400)
    auth: Literal["none", "api_key", "password"] = "none"
    secret: SecretStr = SecretStr("")

    @field_validator("url", "browser_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if value:
            try:
                url = urlsplit(value)
                valid = (
                    url.scheme in {"http", "https"}
                    and url.hostname
                    and not (url.username or url.password or url.query or url.fragment or url.port == 0)
                )
            except ValueError:
                valid = False
            if not valid or any(ch.isspace() or ch == "\\" for ch in value):
                raise ValueError("invalid EVCC URL")
            value = value.removesuffix("/api")
        return value


class Routing(Model):
    users: list[Key] = Field(default_factory=list, max_length=64)
    groups: list[Key] = Field(default_factory=list, max_length=64)


class Vehicle(Routing):
    name: Label
    icon: str = Field("🚘", max_length=12)
    capacity_kwh: float | None = Field(None, gt=0, le=500)
    use_evcc_capacity: bool = True
    loss_percent: float = Field(0, ge=0, le=50)
    preferred_mode: Literal["solar", "smart", "direct"] = "solar"
    percentages: tuple[Percent, Percent] = (30, 60)
    third_percentage: Percent | None = None
    deadlines: tuple[TimeText, TimeText] = ("07:00", "18:00")
    third_deadline: TimeText | None = None
    energy_plans: bool = True
    soc_plans: bool = False


class Loadpoint(Routing):
    name: Label
    enabled: bool = True
    hidden: bool = False


class User(Model):
    name: Label
    ha_user_id: Key | None = None
    language: Locale = "nl"
    enabled: bool = True
    targets: list[Target] = Field(default_factory=list, max_length=24)
    quiet_from: TimeText | None = None
    quiet_until: TimeText | None = None
    actions: list[Literal["solar", "direct", "plan", "cancel"]] = Field(
        default_factory=lambda: ["solar", "direct", "plan", "cancel"]
    )

    @model_validator(mode="after")
    def quiet_hours_pair(self):
        if (self.quiet_from is None) != (self.quiet_until is None):
            raise ValueError("quiet hours require a start and an end")
        return self


class Group(Model):
    name: Label
    users: list[Key] = Field(default_factory=list, max_length=64)
    targets: list[Target] = Field(default_factory=list, max_length=64)


class Settings(Model):
    connection: Connection = Field(default_factory=Connection)
    enabled: bool = False
    dry_run: bool = True
    events: bool = False
    language: Locale = "nl"
    timezone: str = Field("Europe/Amsterdam", max_length=80)
    poll_seconds: int = Field(5, ge=2, le=120)
    identify_seconds: int = Field(6, ge=0, le=120)
    identify_timeout: int = Field(90, ge=2, le=900)
    prompt_minutes: int = Field(30, ge=1, le=720)
    allow_unknown: bool = False
    vehicles: dict[Key, Vehicle] = Field(default_factory=dict, max_length=128)
    loadpoints: dict[Key, Loadpoint] = Field(default_factory=dict, max_length=128)
    users: dict[Key, User] = Field(default_factory=dict, max_length=128)
    groups: dict[Key, Group] = Field(default_factory=dict, max_length=128)
    default_routing: Routing = Field(default_factory=Routing)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("invalid IANA time zone") from None
        return value


class Probe(Model):
    connection: Connection


class Preview(Model):
    amount: str = Field(min_length=1, max_length=80)
    deadline: str = Field(min_length=1, max_length=80)
    vehicle_id: Key | None = None
    loadpoint_id: int | None = Field(None, ge=1, le=1024)
