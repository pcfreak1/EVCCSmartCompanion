from datetime import datetime

from .config import Settings, User, Vehicle
from .flow import Flow
from .integrations import EVVehicle, HomeAssistant, Point, Snapshot
from .notifications import translate
from .storage import Store


class SimulatedCharging:
    """Charging state for the test flow, with no connection to an EVCC server."""

    def __init__(self, vehicle: Vehicle, capacity: float):
        self.vehicle = EVVehicle(id="test-car", name=vehicle.name, capacity_kwh=capacity)
        self.point = Point(
            id=1,
            name="Test",
            vehicle_id=self.vehicle.id,
            connected=True,
            mode="off",
            soc=25 if vehicle.soc_plans else None,
        )
        self.snapshot = Snapshot(
            writable=True, loadpoints={1: self.point}, vehicles={self.vehicle.id: self.vehicle}
        )

    async def state(self) -> Snapshot:
        return self.snapshot.model_copy(deep=True)

    async def plan(self, point: int) -> dict:
        deadline = self.point.plan_time or self.vehicle.plan_time
        return {"planTime": deadline.isoformat()} if deadline else {}

    async def preview(self, point: int, kind: str, value: float, deadline: datetime) -> dict:
        energy = value
        if kind == "soc":
            energy = (value - (self.point.soc or 0)) * (self.vehicle.capacity_kwh or 0) / 100
        return {"duration": energy / 3.7 * 3600}

    async def set_mode(self, point: int, mode: str):
        self.point.mode = mode

    async def set_plan(self, point: int, kind: str, vehicle: str | None, goal: float, deadline: datetime):
        if kind == "soc":
            self.vehicle.plan_soc = goal
            self.vehicle.plan_time = deadline
        else:
            self.point.plan_energy = goal
            self.point.plan_time = deadline

    async def cancel_plan(self, point: int, kind: str, vehicle: str | None):
        if kind == "soc":
            self.vehicle.plan_soc = None
            self.vehicle.plan_time = None
        else:
            self.point.plan_energy = None
            self.point.plan_time = None


class MobileSimulation:
    def __init__(
        self,
        ha: HomeAssistant,
        settings: Settings,
        timezone: str | None,
        target: str,
        vehicle: Vehicle | None,
        reported_capacity: float | None,
    ):
        profile = vehicle or Vehicle(
            name=translate(settings.language, "example_vehicle"),
            third_percentage=90,
            deadlines=("07:00", "12:00"),
            third_deadline="18:00",
        )
        capacity = profile.capacity_kwh or reported_capacity or 26.8
        self.settings = Settings(
            enabled=True,
            dry_run=False,
            language=settings.language,
            timezone=settings.timezone,
            identify_seconds=0,
            prompt_minutes=min(settings.prompt_minutes, 15),
            vehicles={
                "test-car": profile.model_copy(
                    update={"users": ["test-recipient"], "groups": [], "capacity_kwh": capacity}
                )
            },
            users={"test-recipient": User(name="Test", language=settings.language, targets=[target])},
        )
        self.backend = SimulatedCharging(profile, reported_capacity or capacity)
        self.store = Store(None)
        self.flow = Flow(self.store, self.backend, ha, simulation=True)
        self.flow.ha_timezone = timezone

    async def start(self) -> bool:
        self.flow.observe(await self.backend.state(), self.settings)
        await self.dispatch(True)
        return any(prompt["sent"] for prompt in self.store.dashboard()[1])

    async def dispatch(self, ha_ready: bool):
        await self.flow.dispatch(evcc_online=True, ha_ready=ha_ready)

    async def answer(self, event: dict):
        await self.flow.answer(event, self.settings)
        await self.dispatch(True)

    async def clear(self):
        with self.store.transaction() as connection:
            self.flow.close_open(connection)
        await self.dispatch(True)

    def close(self):
        self.store.close()
