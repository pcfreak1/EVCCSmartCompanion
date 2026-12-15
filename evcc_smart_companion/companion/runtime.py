import asyncio
import os
from collections import deque
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from time import monotonic

from sqlalchemy import update
from websockets.exceptions import WebSocketException

from .config import Connection, Settings
from .flow import Flow
from .integrations import EVCC, HomeAssistant, IntegrationError, object_value
from .mobile_simulation import MobileSimulation
from .notification_tests import NotificationTests
from .notifications import SIMULATION_ACTION
from .planning import InputError
from .storage import Store, sessions
from .supervisor import DetectedEVCC, companion_panel, discover_evcc


class Runtime:
    def __init__(
        self, path: Path, ha: HomeAssistant | None = None, evcc_transport=None, supervisor_transport=None
    ):
        self.trace_log: deque = deque(maxlen=150)
        self.store = Store(path)
        self.store.recover()
        self.lock = asyncio.Lock()
        self.simulation_lock = asyncio.Lock()
        self.simulation: MobileSimulation | None = None
        self.wake = asyncio.Event()
        self.supervisor_token = os.getenv("SUPERVISOR_TOKEN", "")
        self.dev = os.getenv("EVCCSC_DEV") == "1" and not self.supervisor_token
        self.evcc_transport = evcc_transport
        self.supervisor_transport = supervisor_transport
        api, ws = "http://supervisor/core/api/", "ws://supervisor/core/websocket"
        token = self.supervisor_token
        if self.dev:
            base = os.getenv("EVCCSC_HA_URL", "http://127.0.0.1:8123").rstrip("/")
            api, ws = f"{base}/api/", f"ws{base[4:]}/api/websocket"
            token = os.getenv("EVCCSC_HA_TOKEN", "")
        self.ha = ha or HomeAssistant(api, ws, token, self.trace)
        self.notification_tests = NotificationTests(self.ha)
        self.settings = self.store.settings()
        self.evcc = EVCC(self.settings.connection, self.trace, self.evcc_transport)
        self.flow = Flow(self.store, self.evcc, self.ha)
        if self.dev:
            self.flow.panel_path = "/"
        self.evcc_status = "waiting" if self.settings.connection.url else "unconfigured"
        self.ha_status = "waiting" if self.ha.token else "unconfigured"
        self.ha_ws = False
        self.evcc_ws = False
        self.next_ha_check = 0.0
        self.next_forecast = 0.0
        self.forecast_cache: list = []
        self.identities: tuple[float, list] = (0, [])
        self.tasks: list[asyncio.Task] = []
        self.ws_task = None

    def trace(self, system, method, operation, status):
        self.trace_log.append({"system": system, "method": method, "operation": operation, "status": status})

    async def start(self):
        self.tasks = [asyncio.create_task(self.poll()), asyncio.create_task(self.listen_ha())]
        self.ws_task = asyncio.create_task(self.listen_evcc(self.evcc))

    async def stop(self):
        tasks = [*self.tasks]
        if self.ws_task:
            tasks.append(self.ws_task)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self.simulation:
            self.simulation.close()
            self.simulation = None
        await self.evcc.close()
        await self.ha.close()
        self.store.close()

    async def configure(self, settings: Settings):
        async with self.lock:
            old_connection = self.settings.connection
            changed = old_connection != settings.connection
            changed_endpoint = old_connection.url != settings.connection.url
            invalidate = changed or settings.dry_run != self.settings.dry_run or not settings.enabled
            with self.store.transaction() as c:
                self.store.save_settings(c, settings)
                if invalidate:
                    self.flow.close_open(c)
                if changed_endpoint:
                    c.execute(update(sessions).where(sessions.c.active.is_(True)).values(active=False))
                self.store.record(c, "configuration_saved")
            self.settings = settings
            if changed:
                if self.ws_task:
                    self.ws_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await self.ws_task
                await self.evcc.close()
                self.evcc = EVCC(settings.connection, self.trace, self.evcc_transport)
                self.flow.evcc = self.evcc
                self.flow.snapshot = None
                self.evcc_status = "waiting" if settings.connection.url else "unconfigured"
                self.forecast_cache = []
                self.next_forecast = 0
                self.ws_task = asyncio.create_task(self.listen_evcc(self.evcc))
            self.wake.set()

    async def account_directory(self, fresh: bool = False):
        valid_until, users = self.identities
        if not fresh and monotonic() < valid_until:
            return users
        users = await self.ha.users()
        self.identities = (monotonic() + 30, users)
        return users

    async def check_ha(self):
        try:
            config = await self.ha.config()
        except IntegrationError as error:
            self.ha_status = error.code
            raise
        self.ha_status = "online"
        timezone = config.get("time_zone")
        self.flow.ha_timezone = timezone if isinstance(timezone, str) else None
        return {"version": config.get("version"), "timezone": self.flow.ha_timezone, "websocket": self.ha_ws}

    async def test_evcc(self, connection: Connection):
        adapter = EVCC(connection, self.trace, self.evcc_transport)
        try:
            result = await adapter.state()
            authenticated = (
                await adapter.auth_status() if result.writable and connection.auth != "none" else None
            )
            return {"snapshot": result, "authenticated": authenticated}
        finally:
            await adapter.close()

    async def simulate_mobile_flow(self, target: str, vehicle_id: str | None) -> bool:
        async with self.simulation_lock:
            if not self.ha_ws:
                raise IntegrationError("ha_events_unavailable")
            vehicle = self.settings.vehicles.get(vehicle_id) if vehicle_id else None
            if vehicle_id and vehicle is None:
                raise InputError("simulation_vehicle_unknown")
            reported = (
                self.flow.snapshot.vehicles.get(vehicle_id) if self.flow.snapshot and vehicle_id else None
            )
            if self.simulation:
                await self.simulation.clear()
                self.simulation.close()
                self.simulation = None
            self.simulation = MobileSimulation(
                self.ha,
                self.settings,
                self.flow.ha_timezone,
                target,
                vehicle,
                reported.capacity_kwh
                if reported and reported.capacity_kwh and reported.capacity_kwh > 0
                else None,
            )
            self.simulation.flow.panel_path = self.flow.panel_path
            return await self.simulation.start()

    @asynccontextmanager
    async def notification_planner(self, reference: str):
        if reference.startswith("test-"):
            async with self.simulation_lock:
                if self.simulation is None:
                    raise InputError("planner_unavailable")
                yield self.simulation.flow, self.simulation.settings, reference[5:]
        else:
            async with self.lock:
                yield self.flow, self.settings, reference

    async def poll_once(self):
        if monotonic() >= self.next_ha_check:
            try:
                await self.check_ha()
            except IntegrationError:
                pass
            if self.supervisor_token and not self.flow.panel_path:
                self.flow.panel_path = await companion_panel(self.supervisor_token, self.supervisor_transport)
            self.next_ha_check = monotonic() + 30
        online = False
        if self.settings.connection.url:
            try:
                snapshot = await self.evcc.state()
            except IntegrationError as error:
                if self.evcc_status != error.code:
                    self.store.record_event("evcc_offline", reason=error.code)
                self.evcc_status = error.code
            else:
                online = True
                self.evcc_status = "online" if snapshot.writable else "read_only"
                if snapshot.writable and not snapshot.grid_forecast:
                    if monotonic() >= self.next_forecast:
                        self.next_forecast = monotonic() + 300
                        with suppress(IntegrationError):
                            rates = await self.evcc.forecast()
                            self.forecast_cache = [rate for rate in rates if isinstance(rate, dict)]
                    snapshot.grid_forecast = self.forecast_cache
                self.flow.observe(snapshot, self.settings)
        await self.flow.dispatch(evcc_online=online, ha_ready=self.ha_ws)
        await self.flow.flush_events(self.settings)
        return online

    async def poll(self):
        backoff = 1
        while True:
            self.wake.clear()
            async with self.lock:
                online = await self.poll_once()
            async with self.simulation_lock:
                if self.simulation:
                    await self.simulation.dispatch(self.ha_ws)
            if online or not self.settings.connection.url:
                backoff = 1
            else:
                backoff = min(backoff * 2, 8)
            delay = min(self.settings.poll_seconds * backoff, 60)
            with suppress(TimeoutError):
                await asyncio.wait_for(self.wake.wait(), timeout=delay)
            # Collapse bursts of EVCC WebSocket deltas into at most one REST refresh per second.
            await asyncio.sleep(1)

    async def listen_evcc(self, instance: EVCC):
        if not instance.config.url:
            return
        delay = 1
        while True:
            try:
                async for _ in instance.changes():
                    delay = 1
                    self.evcc_ws = True
                    self.wake.set()
            except (OSError, ValueError, TimeoutError, WebSocketException):
                pass
            finally:
                self.evcc_ws = False
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    def ha_ready(self, state: bool):
        self.ha_ws = state
        if state:
            self.wake.set()

    async def listen_ha(self):
        if not self.ha.token:
            return
        delay = 1
        while True:
            try:
                async for message in self.ha.mobile_events(self.ha_ready):
                    delay = 1
                    if self.notification_tests.answer(message):
                        continue
                    action = object_value(message.get("data")).get("action")
                    if isinstance(action, str) and action.startswith(SIMULATION_ACTION):
                        async with self.simulation_lock:
                            if self.simulation:
                                await self.simulation.answer(message)
                        continue
                    async with self.lock:
                        await self.flow.answer(message, self.settings)
                    self.wake.set()
            except (IntegrationError, OSError, ValueError, TimeoutError, WebSocketException):
                pass
            finally:
                self.ha_ready(False)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)

    async def discover(self) -> list[DetectedEVCC]:
        return await discover_evcc(
            self.supervisor_token,
            self.trace,
            supervisor_transport=self.supervisor_transport,
            evcc_transport=self.evcc_transport,
        )
