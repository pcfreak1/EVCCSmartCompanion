import asyncio
import hashlib
import hmac
import os
import secrets
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field

from .config import Connection, Key, Model, Preview, Probe, Settings, Target
from .flow import Flow
from .integrations import EVVehicle, IntegrationError, Point, Snapshot, number
from .planning import InputError, parse_amount, parse_deadline
from .runtime import Runtime
from .storage import Store

BASE = Path(__file__).resolve().parents[1]


class TestNotification(Model):
    target: Target
    interactive: bool = False


class Simulation(Model):
    vehicle_id: str | None = Field(None, max_length=100)
    loadpoint_id: int = Field(1, ge=1, le=1024)


class MobileSimulationRequest(Model):
    target: Target
    vehicle_id: Key | None = None


class NotificationPlan(Model):
    amount: str = Field(min_length=1, max_length=80)
    deadline: str = Field(min_length=1, max_length=80)
    force: bool = False


PlanReference = Annotated[str, PathParam(pattern=r"^(?:test-)?[A-Za-z0-9_-]{32}$")]


def create_app(runtime: Runtime | None = None, *, background: bool = True):
    csrf_secret = secrets.token_bytes(32)

    @asynccontextmanager
    async def lifespan(app):
        app.state.runtime = runtime or Runtime(Path(os.getenv("EVCCSC_DATA", "/data")) / "companion.sqlite")
        if background:
            await app.state.runtime.start()
        try:
            yield
        finally:
            await app.state.runtime.stop()

    app = FastAPI(
        title="EVCC Smart Companion", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )

    def state(request: Request) -> Runtime:
        return request.app.state.runtime

    @app.middleware("http")
    async def ingress(request: Request, call_next):
        address = request.client.host if request.client else ""
        current = state(request)
        allowed = address in {"127.0.0.1", "::1"} if current.dev else address == "172.30.32.2"
        if not allowed:
            return JSONResponse({"detail": "ingress_required"}, 403)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"detail": "csrf"}, 403)
            if request.headers.get("content-type", "").split(";", 1)[0] != "application/json":
                return JSONResponse({"detail": "json_required"}, 415)
            if len(await request.body()) > 256_000:
                return JSONResponse({"detail": "payload_too_large"}, 413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'none'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; frame-ancestors 'self'; form-action 'self'; object-src 'none'"
        )
        if not request.url.path.startswith("/assets/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def csrf(user_id: str) -> str:
        return hmac.new(csrf_secret, user_id.encode(), hashlib.sha256).hexdigest()

    async def admin(request: Request) -> str:
        current = state(request)
        user_id = "local-development" if current.dev else request.headers.get("x-remote-user-id", "")
        if not user_id:
            raise HTTPException(403, "unknown_ingress_user")
        if not current.dev:
            try:
                users = await current.account_directory()
            except IntegrationError:
                raise HTTPException(503, "authorization_unavailable") from None
            if not any(
                user.get("id") == user_id
                and user.get("is_active") is True
                and user.get("system_generated") is not True
                and (user.get("is_owner") is True or "system-admin" in (user.get("group_ids") or []))
                for user in users
            ):
                raise HTTPException(403, "admin_required")
        if request.method != "GET" and not hmac.compare_digest(
            request.headers.get("x-csrf-token", "").encode(), csrf(user_id).encode()
        ):
            raise HTTPException(403, "csrf")
        return user_id

    Admin = Annotated[str, Depends(admin)]

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, error):
        # Omit submitted input and exception context. Either can include credentials.
        fields = [".".join(map(str, entry["loc"][1:])) for entry in error.errors()[:15]]
        return JSONResponse({"detail": "validation", "fields": fields}, 422)

    @app.exception_handler(IntegrationError)
    async def integration_failed(_request, error):
        return JSONResponse({"detail": error.code, "upstream_status": error.status}, 502)

    @app.exception_handler(InputError)
    async def planning_failed(_request, error):
        return JSONResponse({"detail": str(error)}, 422)

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/api/bootstrap")
    async def bootstrap(request: Request, user_id: Admin):
        current = state(request)
        return {"csrf": csrf(user_id), "development": current.dev}

    @app.get("/api/settings")
    async def get_settings(request: Request, _user: Admin):
        settings = state(request).settings
        safe = settings.model_dump(mode="json", exclude={"connection": {"secret"}})
        safe["connection"]["secret"] = ""
        return safe

    def preserve_secret(current: Runtime, proposal: Connection) -> Connection:
        old = current.settings.connection
        if (
            proposal.auth != "none"
            and not proposal.secret.get_secret_value()
            and proposal.url == old.url
            and proposal.auth == old.auth
        ):
            return proposal.model_copy(update={"secret": old.secret})
        return proposal

    @app.put("/api/settings")
    async def put_settings(request: Request, settings: Settings, _user: Admin):
        current = state(request)
        settings.connection = preserve_secret(current, settings.connection)
        if settings.enabled and not settings.connection.url:
            raise HTTPException(422, "evcc_unconfigured")
        await current.configure(settings)
        return {"saved": True}

    @app.get("/api/dashboard")
    async def dashboard(request: Request, _user: Admin):
        current = state(request)
        active, pending = current.store.dashboard()
        return {
            "evcc": current.evcc_status,
            "ha": current.ha_status,
            "ha_websocket": current.ha_ws,
            "evcc_websocket": current.evcc_ws,
            "timezone": current.flow.zone(current.settings).key,
            "snapshot": current.flow.snapshot,
            "sessions": active,
            "notifications": pending,
            "history": current.store.history(12),
        }

    @app.get("/api/sessions")
    async def active_sessions(request: Request, _user: Admin):
        active, pending = state(request).store.dashboard()
        return {"sessions": active, "flows": pending}

    @app.get("/api/history")
    async def records(request: Request, _user: Admin):
        return state(request).store.history(150)

    @app.get("/api/diagnostics")
    async def diagnostics(request: Request, _user: Admin):
        return list(reversed(state(request).trace_log))

    @app.post("/api/test/evcc")
    async def test_evcc(request: Request, probe: Probe, _user: Admin):
        current = state(request)
        return await current.test_evcc(preserve_secret(current, probe.connection))

    @app.post("/api/test/ha")
    async def test_ha(request: Request, _user: Admin):
        return await state(request).check_ha()

    @app.post("/api/discover")
    async def discover(request: Request, _user: Admin):
        return await state(request).discover()

    @app.get("/api/directory")
    async def directory(request: Request, _user: Admin):
        current = state(request)
        targets, accounts = await asyncio.gather(
            current.ha.targets(), current.account_directory(fresh=True), return_exceptions=True
        )
        links: dict[str, list[str]] = {}
        links_available = False
        if isinstance(targets, list) and isinstance(accounts, list):
            try:
                links = await current.ha.mobile_users(targets)
                links_available = True
            except IntegrationError:
                pass
        return {
            "targets": targets if isinstance(targets, list) else [],
            "users": [
                {
                    "id": user["id"],
                    "name": user.get("name") or user.get("username") or user["id"],
                    "targets": links.get(user["id"], []),
                }
                for user in accounts
                if user.get("is_active")
                and not user.get("system_generated")
                and isinstance(user.get("id"), str)
            ]
            if isinstance(accounts, list)
            else [],
            "users_available": isinstance(accounts, list),
            "targets_available": isinstance(targets, list),
            "links_available": links_available,
        }

    @app.get("/api/entities")
    async def entities(request: Request, _user: Admin):
        return await state(request).ha.entities()

    @app.post("/api/test/notification")
    async def test_notification(request: Request, test: TestNotification, user_id: Admin):
        current = state(request)
        if test.interactive:
            if not current.ha_ws:
                raise HTTPException(503, "ha_events_unavailable")
            test_id = await current.notification_tests.send(test.target, user_id, current.settings.language)
            return {"sent": True, "test_id": test_id}
        nl = current.settings.language == "nl"
        await current.ha.notify(
            test.target,
            {
                "title": "EVCC Smart Companion",
                "message": "Testnotificatie ontvangen." if nl else "Test notification received.",
            },
        )
        return {"sent": True}

    @app.get("/api/test/notification/{test_id}")
    async def notification_test_status(request: Request, test_id: str, user_id: Admin):
        result = state(request).notification_tests.status(test_id, user_id)
        if result is None:
            raise HTTPException(404, "notification_test_not_found")
        return result

    @app.post("/api/test/charging-flow")
    async def test_charging_flow(request: Request, test: MobileSimulationRequest, _user: Admin):
        sent = await state(request).simulate_mobile_flow(test.target, test.vehicle_id)
        return {"sent": sent}

    @app.get("/api/notification-plan/{reference}")
    async def notification_planner(request: Request, reference: PlanReference, user_id: Admin):
        current = state(request)
        async with current.notification_planner(reference) as (flow, settings, prompt_id):
            return await flow.planner(prompt_id, user_id, settings)

    @app.post("/api/notification-plan/{reference}")
    async def submit_notification_plan(
        request: Request, reference: PlanReference, plan: NotificationPlan, user_id: Admin
    ):
        current = state(request)
        async with current.notification_planner(reference) as (flow, settings, prompt_id):
            try:
                return await flow.submit_plan(
                    prompt_id, user_id, settings, plan.amount, plan.deadline, plan.force
                )
            finally:
                current.wake.set()
                if flow.simulation:
                    await flow.dispatch(evcc_online=False, ha_ready=current.ha_ws)

    @app.post("/api/preview")
    async def preview(request: Request, payload: Preview, _user: Admin):
        current = state(request)
        async with current.lock:
            snapshot = current.flow.snapshot
            point = (
                snapshot.loadpoints.get(payload.loadpoint_id) if snapshot and payload.loadpoint_id else None
            )
            if point and payload.vehicle_id and payload.vehicle_id != point.vehicle_id:
                raise InputError("connection_changed")
            if not point:
                point = Point(id=0, name="Preview", vehicle_id=payload.vehicle_id)
            deadline = parse_deadline(
                payload.deadline, datetime.now(UTC), current.flow.zone(current.settings)
            )
            amount = parse_amount(payload.amount)
            result = current.flow.goal(amount, current.settings, point)
            result.update(deadline=deadline, amount=amount.model_dump(mode="json"), feasibility=None)
            if (
                point.id
                and point.connected
                and snapshot
                and snapshot.writable
                and current.evcc_status == "online"
            ):
                remote = await current.evcc.preview(point.id, result["kind"], result["goal"], deadline)
                duration = number(remote.get("duration"))
                if duration is not None:
                    result["feasibility"] = datetime.now(UTC) + timedelta(seconds=duration) <= deadline
                    result["duration_seconds"] = duration
            return result

    @app.post("/api/simulate")
    async def simulate(request: Request, payload: Simulation, _user: Admin):
        current = state(request)
        settings = current.settings.model_copy(
            update={
                "dry_run": True,
                "enabled": True,
                "identify_seconds": 0,
                "events": False,
            }
        )
        point = Point(
            id=payload.loadpoint_id,
            name=f"#{payload.loadpoint_id}",
            connected=True,
            vehicle_id=payload.vehicle_id,
        )
        vehicles = current.flow.snapshot.vehicles if current.flow.snapshot else {}
        if payload.vehicle_id and payload.vehicle_id not in vehicles:
            vehicles = {
                **vehicles,
                payload.vehicle_id: EVVehicle(id=payload.vehicle_id, name=payload.vehicle_id),
            }
        snapshot = Snapshot(version="0.321.0", writable=True, vehicles=vehicles, loadpoints={point.id: point})
        isolated = Store(None)
        try:
            simulation = Flow(isolated, current.evcc, current.ha)
            simulation.ha_timezone = current.flow.ha_timezone
            simulation.observe(snapshot, settings)
            active, pending = isolated.dashboard()
            return {"sessions": active, "flows": pending, "history": isolated.history()}
        finally:
            isolated.close()

    dist = Path(os.getenv("EVCCSC_WEB", BASE / "frontend" / "dist"))
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/")
    async def index():
        if (dist / "index.html").is_file():
            return FileResponse(dist / "index.html")
        return JSONResponse({"detail": "frontend_unbuilt"}, 503)

    return app


app = create_app()
