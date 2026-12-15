import asyncio
import json
import re
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from math import isfinite
from typing import Any, Protocol
from urllib.parse import quote, urlsplit, urlunsplit

import httpx
from pydantic import BaseModel, Field
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from .config import Connection
from .homeassistant_directory import mobile_links


class IntegrationError(RuntimeError):
    def __init__(self, code: str, status: int | None = None):
        super().__init__(code)
        self.code = code
        self.status = status


Trace = Callable[[str, str, str, int | None], None]


def object_value(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def number(value: Any) -> float | None:
    if type(value) in (int, float) and isfinite(value):
        return float(value)
    return None


def timestamp(value: Any) -> datetime | None:
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value)
            if dt.year > 1 and dt.tzinfo:
                return dt.astimezone(UTC)
        except (ValueError, OverflowError):
            pass
    return None


def optional_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


class EVVehicle(BaseModel):
    id: str
    name: str
    capacity_kwh: float | None = None
    plan_soc: float | None = None
    plan_time: datetime | None = None


class Point(BaseModel):
    id: int
    name: str
    identity: str | None = None
    is_charger: bool = True
    vehicle_id: str | None = None
    vehicle_name: str | None = None
    detecting: bool = False
    connected: bool | None = None
    charging: bool | None = None
    mode: str | None = None
    always_charge: str | None = None
    soc: float | None = None
    power_w: float | None = None
    energy_kwh: float | None = None
    plan_energy: float | None = None
    plan_time: datetime | None = None
    effective_plan_time: datetime | None = None


class Snapshot(BaseModel):
    version: str | None = None
    writable: bool = False
    loadpoints: dict[int, Point]
    vehicles: dict[str, EVVehicle]
    pv_power_w: float | None = None
    grid_power_w: float | None = None
    house_power_w: float | None = None
    current_price: float | None = None
    currency: str | None = None
    grid_forecast: list[dict] = Field(default_factory=list)
    battery: list[dict] = Field(default_factory=list)


class ChargingBackend(Protocol):
    async def state(self) -> Snapshot: ...
    async def plan(self, point: int) -> dict: ...
    async def preview(self, point: int, kind: str, value: float, deadline: datetime) -> dict: ...
    async def set_mode(self, point: int, mode: str): ...
    async def set_plan(self, point: int, kind: str, vehicle: str | None, goal: float, deadline: datetime): ...
    async def cancel_plan(self, point: int, kind: str, vehicle: str | None): ...


def normalize(data: dict) -> Snapshot:
    points = data.get("loadpoints")
    if not isinstance(points, list):
        raise IntegrationError("evcc_state_invalid")
    version = data.get("version")
    version = version if isinstance(version, str) else None
    # Writability is limited to the upstream tags checked for this release.
    writable = bool(version and re.fullmatch(r"v?0\.(?:320|321)\.0", version))
    vehicles = {}
    for key, raw in object_value(data.get("vehicles")).items():
        if not isinstance(raw, dict):
            continue
        plan = object_value(raw.get("plan"))
        vehicles[key] = EVVehicle(
            id=key,
            name=raw.get("title") or key,
            capacity_kwh=number(raw.get("capacity")),
            plan_soc=number(plan.get("soc")),
            plan_time=timestamp(plan.get("time")),
        )
    loadpoints = {}
    for index, raw in enumerate(points, 1):
        if not isinstance(raw, dict):
            continue
        energy_wh = number(raw.get("sessionEnergy", raw.get("chargedEnergy")))
        soc = number(raw.get("vehicleSoc"))
        # These EVCC versions also publish zero for an absent sample.
        if soc is None or not 0 < soc <= 100:
            soc = None
        loadpoints[index] = Point(
            id=index,
            name=raw.get("title") or raw.get("name") or f"#{index}",
            identity=raw.get("name"),
            is_charger=not any(
                raw.get(field) is True
                for field in (
                    "chargerFeatureIntegratedDevice",
                    "chargerFeatureContinuous",
                    "chargerFeatureSwitchDevice",
                    "chargerFeatureHeating",
                )
            ),
            vehicle_id=raw.get("vehicleName") or None,
            vehicle_name=raw.get("vehicleTitle") or None,
            detecting=raw.get("vehicleDetectionActive") is True,
            connected=optional_bool(raw.get("connected")),
            charging=optional_bool(raw.get("charging")),
            mode=raw.get("mode"),
            always_charge=raw.get("alwaysCharge"),
            soc=soc if raw.get("connected") is True else None,
            power_w=number(raw.get("chargePower")),
            energy_kwh=energy_wh / 1000 if energy_wh is not None else None,
            plan_energy=number(raw.get("planEnergy")),
            plan_time=timestamp(raw.get("planTime")),
            effective_plan_time=timestamp(raw.get("effectivePlanTime")),
        )
    forecast = object_value(data.get("forecast")).get("grid")
    rates = (
        [
            {"start": rate.get("start"), "end": rate.get("end"), "value": number(rate.get("value"))}
            for rate in forecast
            if isinstance(rate, dict)
        ]
        if isinstance(forecast, list)
        else []
    )
    batteries = data.get("battery")
    battery = (
        [
            {key: number(value.get(key)) for key in ("power", "soc", "capacity")}
            for value in batteries
            if isinstance(value, dict)
        ]
        if isinstance(batteries, list)
        else []
    )
    return Snapshot(
        version=version,
        writable=writable,
        loadpoints=loadpoints,
        vehicles=vehicles,
        pv_power_w=number(data.get("pvPower")),
        house_power_w=number(data.get("homePower")),
        grid_power_w=number(object_value(data.get("grid")).get("power", data.get("gridPower"))),
        current_price=number(data.get("tariffGrid")),
        currency=data.get("currency"),
        grid_forecast=rates,
        battery=battery,
    )


class EVCC:
    def __init__(self, config: Connection, trace: Trace, transport=None):
        self.config = config
        self.trace = trace
        auth = (
            {"Authorization": f"Bearer {config.secret.get_secret_value()}"}
            if config.auth == "api_key"
            else {}
        )
        self.http = httpx.AsyncClient(
            base_url=config.url or "http://unused.invalid",
            timeout=4,
            follow_redirects=False,
            transport=transport,
            headers=auth,
            trust_env=False,
        )

    async def close(self):
        await self.http.aclose()

    async def _request(self, method: str, path: str, label: str, **kwargs):
        try:
            reply = await self.http.request(method, path, **kwargs)
        except httpx.HTTPError:
            self.trace("evcc", method, label, None)
            raise IntegrationError("evcc_unreachable") from None
        self.trace("evcc", method, label, reply.status_code)
        return reply

    async def login(self):
        reply = await self._request(
            "POST", "api/auth/login", "auth/login", json={"password": self.config.secret.get_secret_value()}
        )
        if not reply.is_success or not reply.cookies.get("auth"):
            raise IntegrationError("evcc_auth", reply.status_code)

    async def request(self, method: str, path: str, label: str):
        if not self.config.url:
            raise IntegrationError("evcc_unconfigured")
        if self.config.auth == "password" and not self.http.cookies.get("auth"):
            await self.login()
        reply = await self._request(method, path, label)
        # Reauthenticate before repeating a read. Never automatically repeat a load command.
        if method == "GET" and reply.status_code == 401 and self.config.auth == "password":
            await self.login()
            reply = await self._request(method, path, label)
        if not reply.is_success:
            code = "evcc_auth" if reply.status_code in (401, 403) else "evcc_rejected"
            raise IntegrationError(code, reply.status_code)
        try:
            data = reply.json() if reply.content else {}
        except ValueError:
            raise IntegrationError("evcc_response_invalid") from None
        return data.get("result", data) if isinstance(data, dict) else data

    async def state(self) -> Snapshot:
        value = await self.request("GET", "api/state", "state")
        try:
            return normalize(object_value(value))
        except (TypeError, ValueError, OverflowError):
            raise IntegrationError("evcc_state_invalid") from None

    async def auth_status(self) -> bool | None:
        authenticated = await self.request("GET", "api/auth/status", "auth/status")
        if self.config.auth != "none" and authenticated is False:
            raise IntegrationError("evcc_auth")
        return optional_bool(authenticated)

    async def forecast(self) -> list:
        data = await self.request("GET", "api/tariff/grid", "tariff/grid")
        rates = object_value(data).get("rates")
        return rates if isinstance(rates, list) else []

    async def plan(self, point: int) -> dict:
        return object_value(await self.request("GET", f"api/loadpoints/{point}/plan", "loadpoints/plan"))

    @staticmethod
    def plan_suffix(value: float, deadline: datetime) -> str:
        return f"{value:g}/{deadline.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')}"

    async def preview(self, point: int, kind: str, value: float, deadline: datetime) -> dict:
        path = f"api/loadpoints/{point}/plan/static/preview/{kind}/{self.plan_suffix(value, deadline)}"
        try:
            return object_value(await self.request("GET", path, "loadpoints/plan/static/preview"))
        except IntegrationError as error:
            if error.status == 400:
                raise IntegrationError(f"{kind}_unsupported", error.status) from None
            raise

    async def set_mode(self, point: int, mode: str):
        if mode not in {"pv", "smart", "now"}:
            raise IntegrationError("mode_unsupported")
        await self.request("POST", f"api/loadpoints/{point}/mode/{mode}", "loadpoints/mode")

    def _plan_path(self, point: int, kind: str, vehicle: str | None) -> str:
        if kind == "soc" and vehicle and re.fullmatch(r"[a-zA-Z0-9_.:-]+", vehicle):
            return f"api/vehicles/{quote(vehicle, safe=':')}/plan/soc"
        if kind == "energy":
            return f"api/loadpoints/{point}/plan/energy"
        raise IntegrationError("invalid_vehicle")

    async def set_plan(self, point: int, kind: str, vehicle: str | None, goal: float, deadline: datetime):
        path = self._plan_path(point, kind, vehicle)
        await self.request("POST", f"{path}/{self.plan_suffix(goal, deadline)}", f"plan/{kind}")

    async def cancel_plan(self, point: int, kind: str, vehicle: str | None):
        path = self._plan_path(point, kind, vehicle)
        await self.request("DELETE", path, f"plan/{kind}")

    async def changes(self) -> AsyncIterator[None]:
        parts = urlsplit(self.config.url)
        ws = urlunsplit(
            ("wss" if parts.scheme == "https" else "ws", parts.netloc, parts.path + "/ws", "", "")
        )
        async with connect(ws, open_timeout=4, close_timeout=1, proxy=None, max_size=2**20) as stream:
            async for _ in stream:
                # The UI WebSocket emits deltas. REST remains the normalized source of truth.
                yield None


class HomeAssistant:
    def __init__(self, api_url: str, websocket_url: str, token: str, trace: Trace, transport=None):
        self.ws_url = websocket_url
        self.token = token
        self.trace = trace
        self.http = httpx.AsyncClient(
            base_url=api_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=5,
            transport=transport,
            follow_redirects=False,
            trust_env=False,
        )

    async def close(self):
        await self.http.aclose()

    async def request(self, method: str, path: str, label: str, **kwargs):
        if not self.token:
            raise IntegrationError("ha_unconfigured")
        try:
            reply = await self.http.request(method, path, **kwargs)
        except httpx.HTTPError:
            self.trace("ha", method, label, None)
            raise IntegrationError("ha_unreachable") from None
        self.trace("ha", method, label, reply.status_code)
        if not reply.is_success:
            raise IntegrationError("ha_rejected", reply.status_code)
        try:
            return reply.json()
        except ValueError:
            raise IntegrationError("ha_response_invalid") from None

    async def config(self):
        return object_value(await self.request("GET", "config", "config"))

    async def targets(self) -> list[str]:
        from pydantic import TypeAdapter, ValidationError

        from .config import Target

        pattern = TypeAdapter(Target)
        services = await self.request("GET", "services", "services")
        result = []
        for domain in services if isinstance(services, list) else ():
            if object_value(domain).get("domain") != "notify":
                continue
            for name in object_value(domain.get("services")):
                try:
                    result.append(pattern.validate_python(f"notify.{name}"))
                except ValidationError:
                    pass
        return sorted(result)

    async def entities(self):
        return await self.request("GET", "states", "states")

    async def notify(self, target: str, payload: dict):
        if not re.fullmatch(r"notify[.]mobile_app_[a-z0-9_]{1,110}", target):
            raise IntegrationError("target_invalid")
        await self.request(
            "POST", f"services/notify/{target.split('.')[1]}", "notify/mobile_app", json=payload
        )

    async def event(self, name: str, payload: dict):
        if not re.fullmatch(r"evcc_smart_companion_[a-z_]+", name):
            raise IntegrationError("event_invalid")
        await self.request("POST", f"events/{name}", name, json=payload)

    async def _auth(self, ws):
        if json.loads(await ws.recv()).get("type") != "auth_required":
            raise IntegrationError("ha_websocket_protocol")
        await ws.send(json.dumps({"type": "auth", "access_token": self.token}))
        if json.loads(await ws.recv()).get("type") != "auth_ok":
            raise IntegrationError("ha_auth")

    async def _read_websocket(self, command: str, error: str):
        try:
            async with asyncio.timeout(8):
                async with connect(
                    self.ws_url, open_timeout=4, close_timeout=1, proxy=None, max_size=8 * 2**20
                ) as ws:
                    await self._auth(ws)
                    await ws.send(json.dumps({"type": command, "id": 1}))
                    result = object_value(json.loads(await ws.recv()))
                    if result.get("id") != 1 or result.get("success") is not True:
                        raise IntegrationError(error)
                    return result.get("result")
        except (OSError, ValueError, TimeoutError, WebSocketException):
            raise IntegrationError(error) from None

    async def users(self) -> list:
        users = await self._read_websocket("config/auth/list", "ha_users_unavailable")
        if not isinstance(users, list):
            raise IntegrationError("ha_users_unavailable")
        return [user for user in users if isinstance(user, dict)]

    async def mobile_users(self, targets: list[str]) -> dict[str, list[str]]:
        if not targets:
            return {}
        error = "ha_mobile_links_unavailable"
        persons, entities, devices = await asyncio.gather(
            self._read_websocket("person/list", error),
            self._read_websocket("config/entity_registry/list", error),
            self._read_websocket("config/device_registry/list", error),
        )
        if not isinstance(persons, dict) or not isinstance(entities, list) or not isinstance(devices, list):
            raise IntegrationError(error)
        return mobile_links(persons, entities, devices, targets)

    async def mobile_events(self, ready: Callable[[bool], None]) -> AsyncIterator[dict]:
        async with connect(self.ws_url, open_timeout=5, close_timeout=1, proxy=None) as ws:
            async with asyncio.timeout(8):
                await self._auth(ws)
                await ws.send(
                    json.dumps(
                        {
                            "id": 1,
                            "type": "subscribe_events",
                            "event_type": "mobile_app_notification_action",
                        }
                    )
                )
                response = object_value(json.loads(await ws.recv()))
                if response.get("id") != 1 or response.get("success") is not True:
                    raise IntegrationError("ha_events_unavailable")
            ready(True)
            async for message in ws:
                entry = object_value(json.loads(message))
                if entry.get("type") == "event" and entry.get("id") == 1:
                    event = object_value(entry.get("event"))
                    if event.get("event_type") == "mobile_app_notification_action":
                        yield event
