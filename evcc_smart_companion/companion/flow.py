import asyncio
from collections import deque
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import insert, select, update

from .config import Settings, Vehicle
from .integrations import ChargingBackend, HomeAssistant, IntegrationError, Point, Snapshot, number, timestamp
from .notifications import (
    CHARGE_ACTION,
    SIMULATION_ACTION,
    allowed_user,
    button,
    local_deadline,
    recipients,
    translate,
)
from .planning import Amount, InputError, energy_for, parse_amount, parse_deadline, suggestions
from .storage import Store, actions, identifier, now_seconds, prompts, sessions

PLAN_STAGES = {"mode", "amount", "deadline", "warning", "manage"}


class Flow:
    def __init__(self, store: Store, evcc: ChargingBackend, ha: HomeAssistant, *, simulation=False):
        self.store = store
        self.evcc = evcc
        self.ha = ha
        self.ha_timezone: str | None = None
        self.snapshot: Snapshot | None = None
        self.history_events: deque = deque(maxlen=200)
        self.simulation = simulation
        self.action_prefix = SIMULATION_ACTION if simulation else CHARGE_ACTION
        self.panel_path = ""

    def zone(self, settings: Settings) -> ZoneInfo:
        try:
            return ZoneInfo(self.ha_timezone or settings.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            return ZoneInfo(settings.timezone)

    def record(self, c, event: str, session, **details):
        data = {
            "session_id": session["id"],
            "loadpoint_id": session["point"],
            "vehicle_id": session["data"].get("vehicle_id"),
            **details,
        }
        self.store.record(c, event, **data)
        self.history_events.append((event, data))

    def profile(self, settings: Settings, point: Point) -> Vehicle:
        vehicle_id = point.vehicle_id
        if vehicle_id and vehicle_id in settings.vehicles:
            return settings.vehicles[vehicle_id]
        remote = self.snapshot.vehicles.get(vehicle_id) if self.snapshot and vehicle_id else None
        name = remote.name if remote else point.vehicle_name or vehicle_id
        return Vehicle(name=(name or translate(settings.language, "unknown"))[:100])

    def audience(self, settings: Settings, point: Point) -> dict:
        profile = self.profile(settings, point)
        location = settings.loadpoints.get(str(point.id))
        explicit = [item for item in (profile, location) if item and (item.users or item.groups)]
        clock = datetime.now(self.zone(settings)).strftime("%H:%M")
        return recipients(settings, explicit or [settings.default_routing], clock)

    @staticmethod
    def close_open(c, session_id: str | None = None):
        query = update(prompts).where(prompts.c.status == "open")
        if session_id:
            query = query.where(prompts.c.session_id == session_id)
        c.execute(query.values(status="closed"))

    def observe(self, snapshot: Snapshot, settings: Settings):
        self.snapshot = snapshot
        current = now_seconds()
        with self.store.transaction() as c:
            live = {
                row["point"]: dict(row)
                for row in c.execute(select(sessions).where(sessions.c.active.is_(True))).mappings()
            }
            # Missing or ambiguous loadpoint readings provide no disconnect signal.
            for index, point in snapshot.loadpoints.items():
                session = live.get(index)
                identity = point.identity or point.name
                if session and (point.connected is False or session["data"]["point_identity"] != identity):
                    c.execute(update(sessions).where(sessions.c.id == session["id"]).values(active=False))
                    self.close_open(c, session["id"])
                    self.record(c, "vehicle_disconnected", session)
                    session = None
                if point.connected is not True:
                    continue
                if session is None:
                    session = {
                        "id": identifier(),
                        "point": index,
                        "active": True,
                        "data": {
                            "started": current,
                            "point_identity": identity,
                            "candidate": point.vehicle_id,
                            "candidate_since": current,
                            "identified": False,
                            "announced": False,
                        },
                    }
                    c.execute(insert(sessions).values(**session))
                    self.record(c, "vehicle_connected", session)
                data = session["data"]
                if data["candidate"] != point.vehicle_id or point.detecting:
                    data.update(candidate=point.vehicle_id, candidate_since=current)
                stable = (
                    not point.detecting and current - data["candidate_since"] >= settings.identify_seconds
                )
                unknown = not point.vehicle_id and current - data["started"] >= settings.identify_timeout
                if stable and (point.vehicle_id or (settings.allow_unknown and unknown)):
                    if not data["identified"] or data.get("vehicle_id") != point.vehicle_id:
                        if data["identified"]:
                            self.close_open(c, session["id"])
                        data.update(
                            identified=True, announced=False, owned_plan=None, vehicle_id=point.vehicle_id
                        )
                        self.record(c, "vehicle_identified", session)
                    location = settings.loadpoints.get(str(index))
                    if (
                        not data["announced"]
                        and settings.enabled
                        and snapshot.writable
                        and point.is_charger
                        and (location is None or location.enabled)
                        and self.prompt(c, session, point, settings, "mode")
                    ):
                        data["announced"] = True
                c.execute(update(sessions).where(sessions.c.id == session["id"]).values(data=data))

    def prompt(self, c, session, point: Point, settings: Settings, stage: str, **context) -> bool:
        prompt_id = identifier()
        zone = self.zone(settings)
        vehicle = self.profile(settings, point)
        payloads = {}
        for target, recipient in self.audience(settings, point).items():
            locale = recipient["locale"]
            name = vehicle.name if point.vehicle_id else (point.vehicle_name or translate(locale, "unknown"))
            title, message, choices = self.content(stage, name, vehicle, zone, locale, context)
            buttons = []
            for name, label, role, value, hint in choices:
                if role not in recipient["roles"]:
                    continue
                token = identifier()
                data = {
                    "target": target,
                    "locale": locale,
                    "users": recipient["roles"][role],
                    "role": role,
                    "verb": name,
                    "value": value,
                }
                c.execute(insert(actions).values(id=token, prompt_id=prompt_id, data=data))
                buttons.append(button(token, label, hint, prefix=self.action_prefix))
            if stage == "manage":
                evcc_url = settings.connection.browser_url or settings.connection.url
                if evcc_url:
                    buttons.append({"action": "URI", "title": translate(locale, "open"), "uri": evcc_url})
            if not buttons and stage not in {"notice", "manage"}:
                continue
            destination = {}
            if self.panel_path and stage in PLAN_STAGES and "plan" in recipient["roles"]:
                reference = ("test-" if self.simulation else "") + prompt_id
                url = f"{self.panel_path}?evccsc_plan={reference}"
                destination = {"clickAction": url, "url": url}
            payloads[target] = {
                "sent": False,
                "cleared": False,
                "payload": {
                    "title": translate(locale, "simulation_title", title=title) if self.simulation else title,
                    "message": message,
                    "data": {
                        "tag": f"evccsc-{prompt_id}",
                        "notification_icon": "mdi:ev-station",
                        "actions": buttons,
                        **destination,
                        **({"timeout": 60 * settings.prompt_minutes} if self.simulation else {}),
                    },
                },
            }
        if not payloads:
            return False
        c.execute(
            insert(prompts).values(
                id=prompt_id,
                session_id=session["id"],
                stage=stage,
                status="open",
                expires=now_seconds() + 60 * settings.prompt_minutes,
                data={"context": context, "deliveries": payloads},
            )
        )
        self.record(c, "notification_queued", session, stage=stage, recipients=len(payloads))
        return True

    def content(self, stage, name, vehicle, zone, locale, context):
        def text(key, **values):
            return translate(locale, key, **values)

        if stage == "mode":
            choices = [
                ("solar", text("solar"), "solar", None, None),
                ("smart", text("smart"), "plan", None, None),
                ("direct", text("direct"), "direct", None, None),
            ]
            choices.sort(key=lambda choice: choice[0] != vehicle.preferred_mode)
            return text("connected", vehicle=name), text("how"), choices
        if stage == "amount":
            choices = (
                [
                    ("amount", f"+{value:g}%", "plan", f"{value:g}", None)
                    for value in self.percentages(vehicle)
                ]
                if vehicle.energy_plans
                else []
            )
            if len(choices) < 3:
                choices.append(("amount", text("manual"), "plan", None, text("manual_hint")))
            return text("smart_title", vehicle=name), text("amount"), choices
        if stage == "deadline":
            amount = Amount.model_validate(context["amount"])
            title = text(f"{amount.kind}_title", vehicle=name, value=f"{amount.value:g}")
            choices = [
                ("deadline", local_deadline(dt, zone, locale), "plan", dt.isoformat(), None)
                for raw in context["suggestions"]
                if (dt := timestamp(raw)) and dt > datetime.now(UTC)
            ]
            if len(choices) < 3:
                choices.append(("deadline", text("other_time"), "plan", None, text("time_hint")))
            return title, text("deadline"), choices
        if stage == "warning":
            title = text("deadline_warning")
            message = text("ready", time=local_deadline(timestamp(context["deadline"]), zone, locale))
            return (
                title,
                message,
                [
                    ("commit", text("continue"), "plan", None, None),
                    ("deadline_again", text("other_time"), "plan", None, None),
                ],
            )
        body = context.get("body", "")
        if stage == "manage":
            plan = context["plan"]
            amount = Amount.model_validate(context["amount"])
            deadline = timestamp(plan["deadline"])
            body = text(f"{amount.kind}_title", vehicle=name, value=f"{amount.value:g}")
            if plan["kind"] == "energy":
                body += "\n" + text("metered", value=plan["goal"])
                if plan.get("stored") is not None:
                    body += "\n" + text("stored", value=plan["stored"])
            body += "\n" + text("ready", time=local_deadline(deadline, zone, locale))
            title = text(context["title"])
            return (
                title,
                body,
                [
                    ("smart", text("change"), "plan", None, None),
                    ("cancel", text("cancel"), "cancel", None, None),
                ],
            )
        if context["title"] == "mode_changed":
            body = text(context["mode"])
        if context["title"] == "error":
            body = text(context["error"])
        return text(context["title"]), body or name, []

    async def dispatch(self, *, evcc_online: bool, ha_ready: bool):
        current = now_seconds()
        with self.store.transaction() as c:
            expired = c.execute(
                update(prompts)
                .where(prompts.c.status == "open", prompts.c.expires <= current)
                .values(status="expired")
                .returning(prompts.c.session_id, prompts.c.stage)
            )
            for session_id, stage in expired:
                self.store.record(c, "notification_expired", session_id=session_id, stage=stage)
            if not ha_ready:
                return
            rows = [
                dict(row)
                for row in c.execute(
                    select(
                        prompts, sessions.c.point, sessions.c.active, sessions.c.data.label("session_data")
                    )
                    .join(sessions, sessions.c.id == prompts.c.session_id)
                    .where(prompts.c.status.not_in(("settled", "processing")))
                    .order_by(prompts.c.expires)
                ).mappings()
            ]
        work = []
        for row in rows:
            clear = row["status"] != "open"
            point = self.snapshot.loadpoints.get(row["point"]) if self.snapshot else None
            if not clear and not (
                evcc_online
                and row["active"]
                and point
                and point.connected is True
                and not point.detecting
                and point.vehicle_id == row["session_data"].get("vehicle_id")
            ):
                continue
            kind = "cleared" if clear else "sent"
            for target, delivery in row["data"]["deliveries"].items():
                retry = delivery.get(f"{kind}_retry", {})
                if not delivery[kind] and retry.get("after", 0) <= current and retry.get("attempts", 0) < 6:
                    work.append((row, target, delivery, clear))
        work.sort(key=lambda entry: not entry[3])
        work = work[:32]
        first_send = next((index for index, entry in enumerate(work) if not entry[3]), len(work))
        for batch in (work[:first_send], work[first_send:]):
            for offset in range(0, len(batch), 8):
                await asyncio.gather(*(self.deliver(*entry) for entry in batch[offset : offset + 8]))

    async def deliver(self, row, target, delivery, clear):
        kind = "cleared" if clear else "sent"
        retry = delivery.setdefault(f"{kind}_retry", {})
        failure = None
        try:
            payload = (
                {"message": "clear_notification", "data": {"tag": f"evccsc-{row['id']}"}}
                if clear
                else delivery["payload"]
            )
            await self.ha.notify(target, payload)
        except IntegrationError as error:
            failure = error.code
            attempts = 6 if error.status in (400, 404) else retry.get("attempts", 0) + 1
            retry.update(attempts=attempts, after=now_seconds() + min(2**attempts, 60))
        else:
            delivery[kind] = True
        changes = {"data": row["data"]}
        if clear and all(
            item["cleared"] or item.get("cleared_retry", {}).get("attempts", 0) >= 6
            for item in row["data"]["deliveries"].values()
        ):
            changes["status"] = "settled"
        with self.store.transaction() as c:
            c.execute(update(prompts).where(prompts.c.id == row["id"]).values(**changes))
            if failure and retry["attempts"] >= 6:
                self.store.record(
                    c,
                    "notification_delivery_failed",
                    session_id=row["session_id"],
                    stage=row["stage"],
                    reason=failure,
                    clearing=clear,
                )
            elif not clear and not failure:
                self.store.record(c, "notification_sent", session_id=row["session_id"], stage=row["stage"])

    async def flush_events(self, settings):
        while self.history_events:
            name, data = self.history_events.popleft()
            if settings.events and name in {
                "vehicle_connected",
                "vehicle_disconnected",
                "vehicle_identified",
                "plan_created",
                "plan_updated",
                "plan_cancelled",
                "notification_answered",
                "flow_completed",
                "flow_failed",
            }:
                try:
                    await self.ha.event(f"evcc_smart_companion_{name}", data)
                except IntegrationError:
                    self.store.record_event("ha_event_failed", event_type=name)

    async def point_for_action(self, session, *, check_version=True) -> Point:
        self.snapshot = await self.evcc.state()
        point = self.snapshot.loadpoints.get(session["point"])
        data = session["data"]
        if (
            not point
            or point.connected is not True
            or point.detecting
            or data.get("vehicle_id") != point.vehicle_id
            or data["point_identity"] != (point.identity or point.name)
        ):
            raise InputError("connection_changed")
        if not point.is_charger:
            raise InputError("mode_unsupported")
        if check_version and not self.snapshot.writable:
            raise InputError("version_unsupported")
        return point

    def find_action(self, token: str):
        with self.store.engine.connect() as c:
            action = c.execute(select(actions).where(actions.c.id == token)).mappings().first()
            if not action:
                return None
            opened = self.open_prompt(c, action["prompt_id"])
            return (action["data"], *opened) if opened else None

    @staticmethod
    def open_prompt(c, prompt_id: str):
        prompt = (
            c.execute(
                select(prompts).where(
                    prompts.c.id == prompt_id, prompts.c.status == "open", prompts.c.expires > now_seconds()
                )
            )
            .mappings()
            .first()
        )
        if not prompt:
            return None
        session = (
            c.execute(
                select(sessions).where(sessions.c.id == prompt["session_id"], sessions.c.active.is_(True))
            )
            .mappings()
            .first()
        )
        return (prompt, session) if session else None

    async def planner_session(self, prompt_id: str, user_id: str, settings: Settings):
        if not settings.enabled:
            raise InputError("planner_unavailable")
        with self.store.engine.connect() as c:
            opened = self.open_prompt(c, prompt_id)
            if not opened or opened[0]["stage"] not in PLAN_STAGES:
                raise InputError("planner_unavailable")
            prompt, session = opened
            targets = {
                action["target"]
                for action in c.scalars(select(actions.c.data).where(actions.c.prompt_id == prompt_id))
                if action["role"] == "plan" and allowed_user(action, user_id)
            }
        if not targets:
            raise InputError("planner_unavailable")
        point = await self.point_for_action(session)
        location = settings.loadpoints.get(str(point.id))
        if location is not None and not location.enabled:
            raise InputError("planner_unavailable")
        access = self.audience(settings, point)
        if not any(
            allowed_user({"users": access.get(target, {}).get("roles", {}).get("plan", [])}, user_id)
            for target in targets
        ):
            raise InputError("planner_unavailable")
        return prompt, session, point

    async def planner(self, prompt_id: str, user_id: str, settings: Settings) -> dict:
        prompt, _session, point = await self.planner_session(prompt_id, user_id, settings)
        profile = self.profile(settings, point)
        context = prompt["data"]["context"]
        zone = self.zone(settings)
        return {
            "vehicle": profile.name,
            "loadpoint": point.name,
            "simulation": self.simulation,
            "dry_run": settings.dry_run,
            "timezone": zone.key,
            "percentages": self.percentages(profile) if profile.energy_plans else [],
            "deadlines": self.deadlines(profile, zone),
            "amount": context.get("amount"),
            "deadline": context.get("deadline") or (context.get("plan") or {}).get("deadline"),
        }

    async def submit_plan(
        self, prompt_id: str, user_id: str, settings: Settings, amount: str, deadline: str, force: bool
    ) -> dict:
        prompt, session, point = await self.planner_session(prompt_id, user_id, settings)
        requested = parse_amount(amount)
        plan = self.goal(requested, settings, point)
        plan["deadline"] = parse_deadline(deadline, datetime.now(UTC), self.zone(settings)).isoformat()
        with self.store.transaction() as c:
            if not self.store.claim(c, prompt_id):
                raise InputError("planner_unavailable")
            self.record(c, "notification_answered", session, stage=prompt["stage"], response="web_plan")
        try:
            outcome = await self.create_plan(
                session, point, settings, plan, requested, warn=not force, notify=False
            )
        except (InputError, IntegrationError) as error:
            with self.store.transaction() as c:
                c.execute(update(prompts).where(prompts.c.id == prompt_id).values(status="failed"))
                self.record(c, "flow_failed", session, reason=str(error))
            raise
        with self.store.transaction() as c:
            status = "open" if outcome == "warning" else "answered"
            c.execute(update(prompts).where(prompts.c.id == prompt_id).values(status=status))
        return {"status": outcome, "plan": plan}

    async def feedback(self, action, error, *, invalid_input=False):
        locale = action["locale"]
        title = translate(locale, "input_error" if invalid_input else "error")
        try:
            await self.ha.notify(
                action["target"],
                {
                    "title": translate(locale, "simulation_title", title=title) if self.simulation else title,
                    "message": translate(locale, str(error)),
                },
            )
        except IntegrationError:
            pass

    async def answer(self, event: dict, settings: Settings):
        data, event_context = event.get("data") or {}, event.get("context") or {}
        if not isinstance(data, dict) or not isinstance(event_context, dict):
            return
        action_id = data.get("action")
        prefix = self.action_prefix
        if (
            not isinstance(action_id, str)
            or not action_id.startswith(prefix)
            or len(action_id) != len(prefix) + 32
        ):
            return
        found = self.find_action(action_id[len(prefix) :])
        if not found or not settings.enabled:
            return
        action, prompt, session = found
        user_id = event_context.get("user_id")
        if (user_id is not None and not isinstance(user_id, str)) or not allowed_user(action, user_id):
            self.store.record_event("action_denied", session_id=session["id"], stage=prompt["stage"])
            return
        raw = action["value"] if action["value"] is not None else data.get("reply_text")
        value = raw if isinstance(raw, str) and len(raw) <= 80 else ""
        try:
            parsed = self.parse_response(action["verb"], value, settings)
        except InputError as error:
            await self.feedback(action, error, invalid_input=True)
            return
        try:
            point = await self.point_for_action(session)
            current = self.audience(settings, point).get(action["target"], {}).get("roles", {})
            if not allowed_user({"users": current.get(action["role"], [])}, user_id):
                return
            location = settings.loadpoints.get(str(point.id))
            if location is not None and not location.enabled:
                return
            if isinstance(parsed, Amount):
                self.goal(parsed, settings, point)
        except (InputError, IntegrationError) as error:
            await self.feedback(action, error)
            return
        with self.store.transaction() as c:
            if not self.store.claim(c, prompt["id"]):
                return
            self.record(c, "notification_answered", session, stage=prompt["stage"], response=action["verb"])
        try:
            await self.advance(action["verb"], parsed, prompt["data"]["context"], session, point, settings)
        except (InputError, IntegrationError) as error:
            with self.store.transaction() as c:
                c.execute(update(prompts).where(prompts.c.id == prompt["id"]).values(status="failed"))
                self.record(c, "flow_failed", session, reason=str(error))
            await self.feedback(action, error)
        else:
            with self.store.transaction() as c:
                c.execute(update(prompts).where(prompts.c.id == prompt["id"]).values(status="answered"))

    def parse_response(self, verb: str, value: str, settings: Settings):
        if verb == "amount":
            return parse_amount(value)
        if verb == "deadline":
            return parse_deadline(value, datetime.now(UTC), self.zone(settings))
        return None

    def goal(self, amount: Amount, settings: Settings, point: Point) -> dict:
        profile = self.profile(settings, point)
        if amount.kind == "soc":
            if not profile.soc_plans or not point.vehicle_id or point.soc is None:
                raise InputError("soc_unsupported")
            if amount.value <= Decimal(str(point.soc)):
                raise InputError("soc_too_low")
            return {"kind": "soc", "goal": int(amount.value)}
        if not profile.energy_plans:
            raise InputError("energy_unsupported")
        remote = self.snapshot.vehicles.get(point.vehicle_id) if self.snapshot and point.vehicle_id else None
        reported = remote.capacity_kwh if remote and remote.capacity_kwh and remote.capacity_kwh > 0 else None
        capacity = (reported or profile.capacity_kwh) if profile.use_evcc_capacity else profile.capacity_kwh
        stored, metered = energy_for(amount, capacity, profile.loss_percent)
        return {
            "kind": "energy",
            "goal": float(metered),
            "stored": float(stored.quantize(Decimal("0.001"))) if stored is not None else None,
            "capacity_kwh": capacity if amount.kind == "percent" else None,
            "loss_percent": profile.loss_percent if amount.kind == "percent" else None,
        }

    @staticmethod
    def percentages(vehicle: Vehicle) -> list[float]:
        values = (
            (*vehicle.percentages, vehicle.third_percentage)
            if vehicle.third_percentage is not None
            else vehicle.percentages
        )
        return list(dict.fromkeys(values))

    @staticmethod
    def deadlines(vehicle: Vehicle, zone: ZoneInfo) -> list[str]:
        deadlines = vehicle.deadlines
        if vehicle.third_deadline is not None:
            deadlines += (vehicle.third_deadline,)
        return [dt.isoformat() for dt in suggestions(deadlines, datetime.now(UTC), zone)]

    def plan_context(self, amount: Amount, settings: Settings, point: Point) -> dict:
        return {
            "amount": amount.model_dump(mode="json"),
            "suggestions": self.deadlines(self.profile(settings, point), self.zone(settings)),
        }

    async def advance(self, verb, parsed, context, session, point, settings):
        if verb in {"smart", "amount", "deadline_again"}:
            with self.store.transaction() as c:
                if verb == "smart":
                    self.prompt(c, session, point, settings, "amount")
                else:
                    amount = parsed if verb == "amount" else Amount.model_validate(context["amount"])
                    self.prompt(
                        c, session, point, settings, "deadline", **self.plan_context(amount, settings, point)
                    )
            return
        if verb in {"solar", "direct"}:
            if not settings.dry_run:
                await self.apply_mode(point, session, "pv" if verb == "solar" else "now")
            with self.store.transaction() as c:
                finished = "dry_run" if settings.dry_run else "mode_changed"
                self.prompt(c, session, point, settings, "notice", title=finished, mode=verb)
                self.record(c, "flow_completed", session, action=verb, dry_run=settings.dry_run)
            return
        if verb == "cancel":
            await self.remove_plan(session, point, settings)
            return
        deadline = parsed if verb == "deadline" else timestamp(context["deadline"])
        if not deadline or deadline <= datetime.now(UTC):
            raise InputError("future_deadline")
        amount = Amount.model_validate(context["amount"])
        plan = self.goal(amount, settings, point)
        plan["deadline"] = deadline.isoformat()
        await self.create_plan(session, point, settings, plan, amount, warn=verb == "deadline")

    @staticmethod
    def plan_tuple(snapshot, point, kind):
        if kind == "energy":
            return point.plan_energy, point.plan_time
        vehicle = snapshot.vehicles.get(point.vehicle_id)
        return (vehicle.plan_soc, vehicle.plan_time) if vehicle else (None, None)

    def matches(self, point, plan):
        goal, deadline = self.plan_tuple(self.snapshot, point, plan["kind"])
        return (
            deadline is not None
            and deadline == timestamp(plan["deadline"])
            and goal is not None
            and abs(goal - plan["goal"]) < 0.00001
        )

    async def verify(self, session, predicate):
        for delay in (0, 0.25, 0.5):
            if delay:
                await asyncio.sleep(delay)
            try:
                point = await self.point_for_action(session)
                if predicate(point):
                    return point
            except IntegrationError:
                continue
        raise InputError("not_verified")

    async def apply_mode(self, point, session, mode):
        def matches(state):
            if mode == "pv":
                return state.mode == "pv" or (state.mode == "smart" and state.always_charge == "off")
            return state.mode == mode

        if matches(point):
            return
        try:
            await self.evcc.set_mode(point.id, mode)
        except IntegrationError as error:
            if error.status is not None and error.status < 500:
                raise
        await self.verify(session, matches)

    def existing(self, point):
        energy, energy_time = self.plan_tuple(self.snapshot, point, "energy")
        soc, soc_time = self.plan_tuple(self.snapshot, point, "soc")
        return bool((energy and energy_time) or (soc and soc_time))

    async def create_plan(self, session, point, settings, plan, amount, *, warn, notify=True):
        deadline = timestamp(plan["deadline"])
        if settings.dry_run:
            with self.store.transaction() as c:
                if notify:
                    self.prompt(c, session, point, settings, "notice", title="dry_run")
                self.record(c, "flow_completed", session, dry_run=True, requested_plan=plan)
            return "dry_run"
        owned = session["data"].get("owned_plan")
        if owned and not self.matches(point, owned):
            raise InputError("plan_changed")
        if owned and owned["kind"] != plan["kind"]:
            raise InputError("existing_plan")
        if point.mode not in {"smart", "pv", "minpv", "now", "off"}:
            raise InputError("mode_unsupported")
        effective = await self.evcc.plan(point.id)
        effective_time = timestamp(effective.get("planTime"))
        if (not owned and (effective_time or self.existing(point))) or (
            owned and (effective_time and effective_time != timestamp(owned["deadline"]))
        ):
            raise InputError("existing_plan")
        preview = await self.evcc.preview(point.id, plan["kind"], plan["goal"], deadline)
        duration = number(preview.get("duration"))
        if warn and duration and datetime.now(UTC) + timedelta(seconds=duration) > deadline:
            if not notify:
                return "warning"
            with self.store.transaction() as c:
                self.prompt(
                    c,
                    session,
                    point,
                    settings,
                    "warning",
                    amount=amount.model_dump(mode="json"),
                    deadline=plan["deadline"],
                )
            return "warning"
        # The preview and the GET plan may take time. Read again before mutating.
        point = await self.point_for_action(session)
        if owned and not self.matches(point, owned):
            raise InputError("plan_changed")
        if not owned and (self.existing(point) or point.effective_plan_time):
            raise InputError("existing_plan")
        if deadline <= datetime.now(UTC):
            raise InputError("future_deadline")
        if not self.matches(point, plan):
            try:
                await self.evcc.set_plan(point.id, plan["kind"], point.vehicle_id, plan["goal"], deadline)
            except IntegrationError as error:
                if error.status is not None and error.status < 500:
                    raise
            point = await self.verify(session, lambda state: self.matches(state, plan))
        session["data"]["owned_plan"] = plan
        with self.store.transaction() as c:
            c.execute(update(sessions).where(sessions.c.id == session["id"]).values(data=session["data"]))
            self.record(c, "plan_accepted", session, **plan)
        if point.mode != "smart":
            point = await self.point_for_action(session)
            if not self.matches(point, plan):
                raise InputError("plan_changed")
            await self.apply_mode(point, session, "smart")
        await self.verify(session, lambda state: self.matches(state, plan) and state.mode == "smart")
        title = "plan_updated" if owned else "plan_created"
        with self.store.transaction() as c:
            if notify:
                self.prompt(
                    c,
                    session,
                    point,
                    settings,
                    "manage",
                    title=title,
                    plan=plan,
                    amount=amount.model_dump(mode="json"),
                )
            self.record(
                c,
                title,
                session,
                deadline=plan["deadline"],
                energy_kwh=plan["goal"] if plan["kind"] == "energy" else None,
                soc=plan["goal"] if plan["kind"] == "soc" else None,
            )
            self.record(c, "flow_completed", session)
        return "saved"

    async def remove_plan(self, session, point, settings):
        plan = session["data"].get("owned_plan")
        if not plan or not self.matches(point, plan):
            raise InputError("plan_changed")
        if settings.dry_run:
            with self.store.transaction() as c:
                self.prompt(c, session, point, settings, "notice", title="dry_run")
                self.record(c, "flow_completed", session, dry_run=True, action="cancel")
            return
        try:
            await self.evcc.cancel_plan(point.id, plan["kind"], point.vehicle_id)
        except IntegrationError as error:
            if error.status is not None and error.status < 500:
                raise
        await self.verify(
            session, lambda state: self.plan_tuple(self.snapshot, state, plan["kind"])[1] is None
        )
        session["data"]["owned_plan"] = None
        with self.store.transaction() as c:
            c.execute(update(sessions).where(sessions.c.id == session["id"]).values(data=session["data"]))
            self.prompt(c, session, point, settings, "notice", title="plan_cancelled")
            self.record(
                c,
                "plan_cancelled",
                session,
                deadline=plan["deadline"],
                energy_kwh=plan["goal"] if plan["kind"] == "energy" else None,
            )
            self.record(c, "flow_completed", session)
