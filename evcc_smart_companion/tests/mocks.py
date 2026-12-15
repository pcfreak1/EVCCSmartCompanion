import asyncio
from collections import defaultdict

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect

MOCK_TOKEN = "local-mock-token"


async def stream_queue(socket: WebSocket, queue: asyncio.Queue, wrap):
    disconnected = asyncio.create_task(socket.receive())
    pending = None
    try:
        while True:
            pending = asyncio.create_task(queue.get())
            await asyncio.wait((disconnected, pending), return_when=asyncio.FIRST_COMPLETED)
            if disconnected.done():
                return
            await socket.send_json(wrap(pending.result()))
    except WebSocketDisconnect:
        pass
    finally:
        tasks = [disconnected] + ([pending] if pending else [])
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class MockEVCC:
    def __init__(self):
        self.app = FastAPI()
        self.offline = False
        self.auth = "none"
        self.fail_after_plan_write = False
        self.calls = []
        self.version = "0.321.0"
        self.duration = 3600
        self.points = [
            {
                "name": "drive",
                "title": "Oprit",
                "connected": False,
                "charging": False,
                "vehicleName": "",
                "vehicleTitle": "",
                "vehicleSoc": 0,
                "vehicleDetectionActive": False,
                "mode": "smart",
                "alwaysCharge": "off",
                "chargePower": 0,
                "sessionEnergy": 0,
                "planEnergy": 0,
            },
            {
                "name": "garage",
                "title": "Garage",
                "connected": False,
                "charging": False,
                "vehicleName": "",
                "mode": "off",
                "alwaysCharge": "off",
                "planEnergy": 0,
            },
        ]
        self.vehicles = {
            "dacia": {"title": "Dacia Spring", "capacity": 26.8},
            "peugeot": {"title": "Peugeot", "capacity": 50},
        }
        self.updates = set()
        self.app.get("/api/state")(self.state)
        self.app.get("/api/auth/status")(self.auth_status)
        self.app.post("/api/auth/login")(self.login)
        self.app.get("/api/tariff/grid")(self.price)
        self.app.get("/api/loadpoints/{point}/plan")(self.plan)
        self.app.get("/api/loadpoints/{point}/plan/static/preview/{kind}/{goal}/{deadline}")(self.preview)
        self.app.post("/api/loadpoints/{point}/mode/{mode}")(self.mode)
        self.app.post("/api/loadpoints/{point}/plan/energy/{goal}/{deadline}")(self.energy)
        self.app.delete("/api/loadpoints/{point}/plan/energy")(self.remove_energy)
        self.app.post("/api/vehicles/{vehicle}/plan/soc/{goal}/{deadline}")(self.soc)
        self.app.delete("/api/vehicles/{vehicle}/plan/soc")(self.remove_soc)
        self.app.post("/mock/loadpoints/{point}")(self.mock_point)
        self.app.websocket("/ws")(self.websocket)

    def verify(self, request: Request):
        if self.offline:
            raise HTTPException(503)
        if self.auth == "api_key" and request.headers.get("authorization") != "Bearer evcc-key":
            raise HTTPException(401)
        if self.auth == "password" and request.cookies.get("auth") != "mock-session":
            raise HTTPException(401)

    def state(self, request: Request):
        self.verify(request)
        return {
            "version": self.version,
            "loadpoints": self.points,
            "vehicles": self.vehicles,
            "pvPower": 3180,
            "homePower": 650,
            "grid": {"power": -2530},
            "tariffGrid": 0.26,
            "currency": "EUR",
            "battery": [{"power": 0, "soc": 78}],
        }

    def auth_status(self, request: Request):
        self.verify(request)
        return True

    async def login(self, request: Request):
        if (await request.json()).get("password") != "evcc-password":
            raise HTTPException(401)
        response = Response()
        response.set_cookie("auth", "mock-session", httponly=True)
        return response

    def price(self, request: Request):
        self.verify(request)
        return {"rates": []}

    def plan(self, point: int, request: Request):
        self.verify(request)
        lp = self.points[point - 1]
        vehicle = self.vehicles.get(lp.get("vehicleName"), {}).get("plan", {})
        return {
            "planId": 1 if (lp.get("planTime") or vehicle.get("time")) else 0,
            "planTime": lp.get("planTime") or vehicle.get("time") or "0001-01-01T00:00:00Z",
            "duration": self.duration,
            "power": 3700,
            "plan": [],
        }

    def preview(self, point: int, kind: str, goal: float, deadline: str, request: Request):
        self.verify(request)
        has_soc = self.points[point - 1].get("vehicleSoc", 0) > 0
        if has_soc == (kind == "energy"):
            raise HTTPException(400)
        return {"planTime": deadline, "duration": self.duration, "power": 3700}

    def mode(self, point: int, mode: str, request: Request):
        self.verify(request)
        self.calls.append(("mode", point, mode))
        lp = self.points[point - 1]
        lp["mode"] = "smart" if mode == "pv" else mode
        if mode == "pv":
            lp["alwaysCharge"] = "off"
        return {"mode": lp["mode"]}

    def energy(self, point: int, goal: float, deadline: str, request: Request):
        self.verify(request)
        self.calls.append(("energy", point, goal, deadline))
        self.points[point - 1].update(planEnergy=goal, planTime=deadline)
        if self.fail_after_plan_write:
            raise HTTPException(503)
        return {"energy": goal, "time": deadline}

    def remove_energy(self, point: int, request: Request):
        self.verify(request)
        self.calls.append(("remove_energy", point))
        self.points[point - 1].update(planEnergy=0, planTime=None)
        return {}

    def soc(self, vehicle: str, goal: int, deadline: str, request: Request):
        self.verify(request)
        self.calls.append(("soc", vehicle, goal, deadline))
        self.vehicles[vehicle]["plan"] = {"soc": goal, "time": deadline}
        return {"soc": goal, "time": deadline}

    def remove_soc(self, vehicle: str, request: Request):
        self.verify(request)
        self.calls.append(("remove_soc", vehicle))
        self.vehicles[vehicle].pop("plan", None)
        return {}

    def plug(self, point=1, vehicle="dacia", soc=0):
        self.points[point - 1].update(
            connected=True,
            vehicleName=vehicle,
            vehicleTitle=self.vehicles.get(vehicle, {}).get("title", ""),
            vehicleSoc=soc,
            vehicleDetectionActive=False,
        )

    async def mock_point(self, point: int, data: dict):
        self.points[point - 1].update(data)
        for listener in self.updates:
            listener.put_nowait({"loadpoints": [self.points[point - 1]]})
        return self.points[point - 1]

    async def websocket(self, socket: WebSocket):
        await socket.accept()
        queue = asyncio.Queue()
        self.updates.add(queue)
        try:
            await stream_queue(socket, queue, lambda event: event)
        finally:
            self.updates.remove(queue)


class MockHA:
    def __init__(self):
        self.app = FastAPI()
        self.offline = False
        self.notifications = defaultdict(list)
        self.events = []
        self.listeners = set()
        self.users = [
            {
                "id": "alice",
                "name": "Alice",
                "is_active": True,
                "is_owner": True,
                "group_ids": ["system-admin"],
            },
            {"id": "bob", "name": "Bob", "is_active": True, "is_owner": False, "group_ids": ["system-users"]},
        ]
        self.persons = {
            "storage": [
                {"user_id": "alice", "device_trackers": ["device_tracker.alice_phone"]},
                {"user_id": "bob", "device_trackers": ["device_tracker.bob_phone"]},
            ],
            "config": [],
        }
        self.mobile_devices = [{"id": user["id"], "name": user["name"]} for user in self.users]
        self.mobile_entities = [
            {"platform": "mobile_app", "entity_id": entity_id, "device_id": device}
            for device in ("alice", "bob")
            for entity_id in (f"device_tracker.{device}_phone", f"notify.{device}_phone")
        ]
        self.app.get("/api/config")(self.config)
        self.app.get("/api/services")(self.services)
        self.app.get("/api/states")(self.states)
        self.app.post("/api/services/notify/{target}")(self.notify)
        self.app.post("/api/events/{name}")(self.record)
        self.app.get("/mock/notifications")(self.inspect)
        self.app.post("/mock/mobile-action")(self.action)
        self.app.websocket("/api/websocket")(self.websocket)

    def verify(self, request):
        if self.offline:
            raise HTTPException(503)
        if request.headers.get("authorization") != f"Bearer {MOCK_TOKEN}":
            raise HTTPException(401)

    def config(self, request: Request):
        self.verify(request)
        return {"version": "2026.12.0", "time_zone": "Europe/Amsterdam"}

    def services(self, request: Request):
        self.verify(request)
        return [
            {"domain": "notify", "services": {"mobile_app_alice": {}, "mobile_app_bob": {}, "notify": {}}}
        ]

    def states(self, request: Request):
        self.verify(request)
        return [
            {
                "entity_id": "sensor.pv_power",
                "state": "3180",
                "attributes": {"friendly_name": "Zonnepanelen", "unit_of_measurement": "W"},
                "last_updated": "2026-12-15T07:00:00Z",
            }
        ]

    async def notify(self, target: str, request: Request):
        self.verify(request)
        self.notifications[target].append(await request.json())
        return []

    async def record(self, name: str, request: Request):
        self.verify(request)
        self.events.append((name, await request.json()))
        return {"message": "Event fired."}

    def inspect(self):
        return dict(self.notifications)

    async def action(self, data: dict):
        for queue in self.listeners:
            queue.put_nowait(
                {
                    "event_type": "mobile_app_notification_action",
                    "data": {"action": data["action"], "reply_text": data.get("reply_text")},
                    "context": {"user_id": data.get("user_id")},
                }
            )
        return {"listeners": len(self.listeners)}

    async def websocket(self, socket: WebSocket):
        await socket.accept()
        await socket.send_json({"type": "auth_required", "ha_version": "2026.12.0"})
        auth = await socket.receive_json()
        if auth.get("access_token") != MOCK_TOKEN or self.offline:
            await socket.send_json({"type": "auth_invalid"})
            await socket.close()
            return
        await socket.send_json({"type": "auth_ok"})
        message = await socket.receive_json()
        key = message["id"]
        directory = {
            "config/auth/list": self.users,
            "person/list": self.persons,
            "config/device_registry/list": self.mobile_devices,
            "config/entity_registry/list": self.mobile_entities,
        }
        if message["type"] in directory:
            await socket.send_json(
                {"id": key, "type": "result", "success": True, "result": directory[message["type"]]}
            )
            return
        if message["type"] != "subscribe_events" or message["event_type"] != "mobile_app_notification_action":
            await socket.send_json({"id": key, "type": "result", "success": False})
            return
        queue = asyncio.Queue()
        self.listeners.add(queue)
        try:
            await socket.send_json({"id": key, "type": "result", "success": True})
            await stream_queue(socket, queue, lambda event: {"id": key, "type": "event", "event": event})
        finally:
            self.listeners.remove(queue)
