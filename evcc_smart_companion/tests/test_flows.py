import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import update

from companion import notification_tests
from companion.app import create_app
from companion.config import Connection, Settings
from companion.integrations import HomeAssistant, IntegrationError
from companion.planning import InputError
from companion.runtime import Runtime
from companion.storage import prompts, sessions
from tests.mocks import MOCK_TOKEN, MockEVCC, MockHA

DEMO = Path(__file__).resolve().parents[1] / "examples" / "demo.json"


class Stack:
    def __init__(self, path):
        self.evcc = MockEVCC()
        self.ha = MockHA()
        self.path = path
        self.runtime = self.create_runtime()
        self.settings = Settings.model_validate_json(DEMO.read_text(encoding="utf-8-sig"))
        self.settings.dry_run = False
        self.settings.events = True
        self.runtime.settings = self.settings
        with self.runtime.store.transaction() as connection:
            self.runtime.store.save_settings(connection, self.settings)

    def create_runtime(self):
        ha = HomeAssistant(
            "http://mock-ha/api/",
            "ws://mock-ha/api/websocket",
            MOCK_TOKEN,
            lambda *_: None,
            httpx.ASGITransport(app=self.ha.app),
        )
        runtime = Runtime(self.path, ha=ha, evcc_transport=httpx.ASGITransport(app=self.evcc.app))
        runtime.evcc.config = Connection(url="http://mock-evcc")
        runtime.ha_ws = True
        return runtime

    async def tick(self):
        async with self.runtime.lock:
            await self.runtime.poll_once()

    async def restart(self):
        await self.runtime.stop()
        self.runtime = self.create_runtime()
        self.settings = self.runtime.settings

    def find(self, title, target="mobile_app_alice"):
        for note in reversed(self.ha.notifications[target]):
            for button in note.get("data", {}).get("actions", []):
                if button["title"] == title:
                    return button["action"]
        raise AssertionError(f"Missing action {title!r} in {self.ha.notifications[target]}")

    async def answer(self, token, user="alice", reply=None, *, dispatch=True):
        async with self.runtime.lock:
            await self.runtime.flow.answer(
                {"data": {"action": token, "reply_text": reply}, "context": {"user_id": user}}, self.settings
            )
        if dispatch:
            await self.tick()

    async def start_smart(self):
        self.evcc.plug()
        await self.tick()
        await self.answer(self.find("Slimladen"))

    async def choose_amount(self):
        await self.start_smart()
        await self.answer(self.find("+30%"))

    async def submit_deadline(self):
        deadline = (datetime.now(UTC) + timedelta(days=1)).replace(microsecond=0)
        await self.answer(self.find("Ander tijdstip"), reply=deadline.isoformat())


@pytest_asyncio.fixture
async def stack(tmp_path):
    instance = Stack(tmp_path / "companion.sqlite")
    yield instance
    await instance.runtime.stop()


async def test_full_energy_flow_multiple_phones_updates_and_cancels(stack):
    stack.evcc.points[0]["sessionEnergy"] = 1700
    await stack.choose_amount()
    await stack.submit_deadline()
    assert stack.evcc.calls[0][:3] == ("energy", 1, 8.04)
    assert any("Laadplan ingesteld" == m.get("title") for m in stack.ha.notifications["mobile_app_alice"])
    assert any("Charging plan set" == m.get("title") for m in stack.ha.notifications["mobile_app_bob"])
    assert any(m["message"] == "clear_notification" for m in stack.ha.notifications["mobile_app_bob"])
    await stack.answer(stack.find("Wijzigen"))
    await stack.answer(stack.find("+60%"))
    await stack.submit_deadline()
    assert stack.evcc.calls[1][:3] == ("energy", 1, 16.08)
    await stack.answer(stack.find("Annuleren"))
    assert stack.evcc.calls[-1] == ("remove_energy", 1)
    assert stack.evcc.points[0]["planTime"] is None
    assert {name for name, _ in stack.ha.events} >= {
        "evcc_smart_companion_vehicle_identified",
        "evcc_smart_companion_plan_created",
        "evcc_smart_companion_plan_updated",
        "evcc_smart_companion_plan_cancelled",
    }


async def test_deduplicates_polling_group_targets_and_concurrent_responses(stack):
    await stack.start_smart()
    for _ in range(3):
        await stack.tick()
    assert (
        sum(
            note.get("title") == "Dacia Spring aangesloten"
            for note in stack.ha.notifications["mobile_app_alice"]
        )
        == 1
    )
    await stack.answer(stack.find("+30%"))
    token = stack.find("Ander tijdstip")
    other = stack.find("Another time", "mobile_app_bob")
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    await asyncio.gather(
        stack.answer(token, reply=future),
        stack.answer(other, "bob", future),
        stack.answer(token, reply=future),
    )
    assert [entry[0] for entry in stack.evcc.calls] == ["energy"]


async def test_session_waits_for_stable_identification(stack, monkeypatch):
    stack.settings.identify_seconds = 6
    clock = 100
    monkeypatch.setattr("companion.flow.now_seconds", lambda: clock)
    stack.evcc.points[0].update(connected=True, vehicleDetectionActive=True)
    await stack.tick()
    assert not stack.runtime.store.dashboard()[1]
    stack.evcc.plug()
    await stack.tick()
    clock += 5
    await stack.tick()
    assert not stack.runtime.store.dashboard()[1]
    clock += 1
    # In production the timestamp is shared with expiration. Test the durable queued stage directly.
    stack.runtime.flow.observe(await stack.runtime.evcc.state(), stack.settings)
    active, prompts_ = stack.runtime.store.dashboard()
    assert active[0]["identified"]
    assert prompts_[0]["stage"] == "mode"


async def test_multiple_vehicles_and_loadpoints(stack):
    stack.evcc.plug(1, "dacia")
    stack.evcc.plug(2, "peugeot", soc=44)
    await stack.tick()
    active, pending = stack.runtime.store.dashboard()
    assert {item["vehicle_id"] for item in active} == {"dacia", "peugeot"}
    assert len({item["session_id"] for item in pending}) == 2
    assert stack.runtime.flow.snapshot.loadpoints[2].soc == 44
    assert stack.runtime.flow.snapshot.loadpoints[1].soc is None


async def test_optional_unknown_vehicle_timeout(stack):
    stack.settings.allow_unknown = True
    stack.evcc.plug(vehicle="")
    await stack.tick()
    assert not stack.runtime.store.dashboard()[1]
    with stack.runtime.store.transaction() as connection:
        data = stack.runtime.store.dashboard()[0][0].copy()
        session_id = data.pop("session_id")
        data.pop("loadpoint_id")
        data["started"] -= 120
        connection.execute(update(sessions).where(sessions.c.id == session_id).values(data=data))
    await stack.tick()
    assert stack.find("Slimladen")


async def test_disconnect_invalidates_old_notification_and_replug_has_new_id(stack):
    await stack.choose_amount()
    original = stack.runtime.store.dashboard()[0][0]["session_id"]
    token = stack.find("Ander tijdstip")
    stack.evcc.points[0]["connected"] = False
    await stack.tick()
    stack.evcc.plug()
    await stack.tick()
    new = stack.runtime.store.dashboard()[0][0]["session_id"]
    assert new != original
    await stack.answer(token, reply="morgen 07:00")
    assert not stack.evcc.calls


async def test_vehicle_switch_before_command_is_refused(stack):
    await stack.choose_amount()
    stack.evcc.plug(vehicle="peugeot")
    await stack.submit_deadline()
    assert not stack.evcc.calls
    assert any(
        row["message"] == "Voertuig of laadpunt is gewijzigd."
        for row in stack.ha.notifications["mobile_app_alice"]
    )


async def test_restart_continues_open_deadline_flow_once(stack):
    await stack.choose_amount()
    notification_count = len(stack.ha.notifications["mobile_app_alice"])
    await stack.restart()
    await stack.tick()
    assert len(stack.ha.notifications["mobile_app_alice"]) == notification_count
    await stack.submit_deadline()
    assert len(stack.evcc.calls) == 1


async def test_restart_does_not_replay_processing_command(stack):
    await stack.choose_amount()
    token = stack.find("Ander tijdstip")
    _, prompt, _ = stack.runtime.flow.find_action(token[7:])
    with stack.runtime.store.transaction() as connection:
        assert stack.runtime.store.claim(connection, prompt["id"])
    await stack.restart()
    await stack.answer(token, reply="morgen 08:00")
    assert not stack.evcc.calls
    assert any(entry["event"] == "action_interrupted" for entry in stack.runtime.store.history())


async def test_expired_and_unauthorized_actions(stack):
    stack.evcc.plug()
    await stack.tick()
    token = stack.find("Direct laden")
    await stack.answer(token, user="bob")
    await stack.answer(token, user=None)
    with stack.runtime.store.transaction() as connection:
        connection.execute(update(prompts).values(expires=0))
    await stack.answer(token)
    assert not stack.evcc.calls
    assert sum(row["event"] == "action_denied" for row in stack.runtime.store.history()) == 2
    assert any(note["message"] == "clear_notification" for note in stack.ha.notifications["mobile_app_alice"])


async def test_temporary_evcc_and_ha_outage(stack, monkeypatch):
    stack.ha.offline = True
    stack.evcc.offline = True
    stack.evcc.plug()
    await stack.tick()
    assert stack.runtime.evcc_status == "evcc_rejected"
    assert not stack.runtime.store.dashboard()[0]
    stack.evcc.offline = False
    await stack.tick()
    assert stack.runtime.store.dashboard()[1][0]["sent"] == 0
    stack.ha.offline = False
    monkeypatch.setattr("companion.flow.now_seconds", lambda: datetime.now(UTC).timestamp() + 3)
    await stack.tick()
    assert stack.find("Slimladen")
    assert stack.runtime.store.dashboard()[1][0]["sent"] == 2


async def test_ambiguous_network_result_is_verified_without_repeating_post(stack):
    stack.evcc.fail_after_plan_write = True
    await stack.choose_amount()
    await stack.submit_deadline()
    assert len(stack.evcc.calls) == 1
    assert stack.find("Wijzigen")


async def test_external_plan_is_preserved(stack):
    await stack.choose_amount()
    stack.evcc.points[0].update(planTime=(datetime.now(UTC) + timedelta(days=2)).isoformat(), planEnergy=5)
    await stack.submit_deadline()
    assert not stack.evcc.calls
    assert stack.evcc.points[0]["planEnergy"] == 5


async def test_external_edit_blocks_our_cancel(stack):
    await stack.choose_amount()
    await stack.submit_deadline()
    stack.evcc.points[0]["planEnergy"] = 44
    await stack.answer(stack.find("Annuleren"))
    assert len(stack.evcc.calls) == 1
    assert stack.evcc.points[0]["planEnergy"] == 44


async def test_bad_text_is_recoverable_and_soc_plan_is_distinct(stack):
    stack.evcc.plug(vehicle="peugeot", soc=42)
    await stack.tick()
    await stack.answer(stack.find("Slimladen"))
    token = stack.find("Zelf invoeren")
    await stack.answer(token, reply="105")
    await stack.answer(token, reply="SoC 20")
    await stack.answer(token, reply="SoC 80")
    await stack.submit_deadline()
    assert stack.evcc.calls[0][:3] == ("soc", "peugeot", 80)
    await stack.answer(stack.find("Annuleren"))
    assert stack.evcc.calls[-1] == ("remove_soc", "peugeot")


async def test_evcc_read_only_unknown_version_and_password_or_key(stack):
    stack.evcc.plug()
    stack.evcc.version = "0.319.0"
    await stack.tick()
    assert stack.runtime.evcc_status == "read_only"
    assert not stack.runtime.store.dashboard()[1]
    stack.evcc.version = "0.320.0"
    stack.evcc.auth = "password"
    result = await stack.runtime.test_evcc(
        Connection(url="http://evcc", auth="password", secret="evcc-password")
    )
    assert result["snapshot"].writable
    assert result["authenticated"] is True
    stack.evcc.auth = "api_key"
    with pytest.raises(IntegrationError, match="evcc_auth"):
        await stack.runtime.test_evcc(Connection(url="http://evcc"))
    assert (await stack.runtime.test_evcc(Connection(url="http://evcc", auth="api_key", secret="evcc-key")))[
        "authenticated"
    ] is True


async def test_dry_run_and_modes(stack):
    stack.settings.dry_run = True
    await stack.choose_amount()
    await stack.submit_deadline()
    assert not stack.evcc.calls
    assert any("Testmodus" in note.get("title", "") for note in stack.ha.notifications["mobile_app_alice"])
    stack.settings.dry_run = False
    stack.evcc.points[0].update(connected=False, mode="smart", alwaysCharge="on")
    await stack.tick()
    stack.evcc.plug()
    await stack.tick()
    await stack.answer(stack.find("Zonneladen"))
    assert stack.evcc.calls == [("mode", 1, "pv")]
    assert stack.evcc.points[0]["alwaysCharge"] == "off"


async def test_interactive_notification_answers_are_scoped_and_expire(stack, monkeypatch):
    clock = 0
    monkeypatch.setattr(notification_tests, "monotonic", lambda: clock)
    tests = stack.runtime.notification_tests
    target = "notify.mobile_app_alice"
    first = await tests.send(target, "alice", "nl")
    first_actions = stack.ha.notifications["mobile_app_alice"][-1]["data"]["actions"]
    second = await tests.send(target, "bob", "nl")
    second_actions = stack.ha.notifications["mobile_app_alice"][-1]["data"]["actions"]

    assert tests.status(first, "bob") is None
    assert tests.status(second, "bob") == {"status": "waiting"}
    assert tests.answer({"data": {"action": second_actions[1]["action"]}})
    assert tests.answer({"data": {"action": second_actions[0]["action"]}})
    assert tests.status(second, "bob") == {"status": "answered", "choice": "b"}
    assert tests.status(first, "alice") == {"status": "waiting"}
    assert not tests.answer({"data": {"action": "EVCCSC_" + "a" * 32}})

    clock = notification_tests.TEST_WINDOW
    assert tests.answer({"data": {"action": first_actions[0]["action"]}})
    assert tests.status(first, "alice") == {"status": "expired"}
    assert not stack.evcc.calls


async def test_mobile_simulation_uses_saved_vehicle_presets_and_is_isolated(stack):
    stack.settings.enabled = False
    stack.evcc.offline = True
    stack.settings.vehicles["dacia"].third_percentage = 90
    stack.settings.vehicles["dacia"].third_deadline = "21:00"
    target = "notify.mobile_app_alice"
    assert await stack.runtime.simulate_mobile_flow(target, "dacia")
    simulation = stack.runtime.simulation

    async def press(title):
        token = stack.find(title)
        assert token.startswith("EVCCSC_SIM_")
        event = {"data": {"action": token}, "context": {"user_id": "alice"}}
        await stack.runtime.flow.answer(event, stack.settings)
        await simulation.answer(event)

    await press("Slimladen")
    notes = stack.ha.notifications["mobile_app_alice"]
    assert [action["title"] for action in notes[-1]["data"]["actions"]] == ["+30%", "+60%", "+90%"]
    await press("+90%")
    buttons = notes[-1]["data"]["actions"]
    assert len(buttons) == 3
    assert "21:00" in buttons[2]["title"]
    deadline_tag = notes[-1]["data"]["tag"]
    await press(buttons[2]["title"])
    assert notes[-2] == {"message": "clear_notification", "data": {"tag": deadline_tag}}
    assert notes[-1]["title"] == "Test · Laadplan ingesteld"
    assert "90% bijladen" in notes[-1]["message"]
    assert "24.12 kWh aan de laadpaal" in notes[-1]["message"]
    await press("Wijzigen")
    await press("+30%")
    await press(notes[-1]["data"]["actions"][2]["title"])
    assert notes[-1]["title"] == "Test · Laadplan gewijzigd"
    assert "8.04 kWh aan de laadpaal" in notes[-1]["message"]
    await press("Annuleren")
    assert notes[-1]["title"] == "Test · Laadplan geannuleerd"
    assert not stack.evcc.calls
    assert not stack.runtime.store.dashboard()[0]
    assert not stack.runtime.store.history()


async def test_notification_planner_reuses_real_flow_authorization_and_verification(stack):
    flow = stack.runtime.flow
    flow.panel_path = "/app/local_evcc_smart_companion"
    stack.evcc.plug()
    await stack.tick()
    notes = stack.ha.notifications["mobile_app_alice"]
    link = notes[-1]["data"]["clickAction"]
    assert link == notes[-1]["data"]["url"]
    assert link.startswith("/app/local_evcc_smart_companion?evccsc_plan=")
    prompt_id = link.split("=", 1)[1]
    with pytest.raises(InputError, match="planner_unavailable"):
        await flow.planner(prompt_id, "another-admin", stack.settings)
    assert (await flow.planner(prompt_id, "alice", stack.settings))["vehicle"] == "Dacia Spring"

    soon = (datetime.now(UTC) + timedelta(minutes=10)).isoformat()
    warning = await flow.submit_plan(prompt_id, "alice", stack.settings, "30", soon, False)
    assert warning["status"] == "warning"
    assert not stack.evcc.calls
    assert len(notes) == 1

    deadline = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    result = await flow.submit_plan(prompt_id, "alice", stack.settings, "30", deadline, False)
    assert result["status"] == "saved"
    assert result["plan"]["goal"] == 8.04
    assert [call[:2] for call in stack.evcc.calls] == [("energy", 1)]
    with pytest.raises(InputError, match="planner_unavailable"):
        await flow.submit_plan(prompt_id, "alice", stack.settings, "60", deadline, False)
    await stack.tick()
    assert [note["message"] for note in notes[1:]] == ["clear_notification"]


async def test_fastapi_ingress_admin_csrf_secret_and_validation(stack):
    runtime = stack.runtime
    runtime.dev = False

    async def directory():
        return stack.ha.users

    runtime.account_directory = directory
    app = create_app(runtime, background=False)
    async with app.router.lifespan_context(app):
        ingress = httpx.ASGITransport(app=app, client=("172.30.32.2", 1122))
        external = httpx.ASGITransport(app=app, client=("172.30.32.3", 1122))
        async with httpx.AsyncClient(transport=external, base_url="http://test") as client:
            response = await client.get("/api/bootstrap", headers={"x-remote-user-id": "alice"})
            assert response.status_code == 403
        async with httpx.AsyncClient(transport=ingress, base_url="http://test") as client:
            assert (await client.get("/api/bootstrap")).status_code == 403
            assert (
                await client.get("/api/bootstrap", headers={"x-remote-user-id": "bob"})
            ).status_code == 403
            planner = f"/api/notification-plan/{'a' * 32}"
            assert (await client.get(planner, headers={"x-remote-user-id": "bob"})).status_code == 403
            client.headers["x-remote-user-id"] = "alice"
            boot = (await client.get("/api/bootstrap")).json()
            assert (await client.put("/api/settings", json={})).status_code == 403
            assert (await client.post(planner, json={})).status_code == 403
            client.headers["x-csrf-token"] = boot["csrf"]
            assert (
                await client.put("/api/settings", json={}, headers={"sec-fetch-site": "cross-site"})
            ).status_code == 403
            settings = (await client.get("/api/settings")).json()
            settings["connection"].update(auth="api_key", secret="credential")
            assert (await client.put("/api/settings", json=settings)).status_code == 200
            assert "credential" not in (await client.get("/api/settings")).text
            settings["connection"].update(url="https://username:secret@local.invalid")
            bad = await client.put("/api/settings", json=settings)
            assert bad.status_code == 422 and "username" not in bad.text and "credential" not in bad.text
            assert (
                await client.post("/api/test/notification", json={"target": "switch.turn_on"})
            ).status_code == 422
            runtime.ha_ws = False
            unavailable = await client.post(
                "/api/test/notification", json={"target": "notify.mobile_app_alice", "interactive": True}
            )
            assert unavailable.status_code == 503
            assert unavailable.json() == {"detail": "ha_events_unavailable"}
            assert not stack.ha.notifications


async def test_temporary_vehicle_detection_does_not_duplicate_notification(stack):
    stack.evcc.plug()
    await stack.tick()
    before = stack.runtime.store.dashboard()[1][0]["id"]
    stack.evcc.points[0].update(vehicleDetectionActive=True, vehicleName="")
    await stack.tick()
    stack.evcc.plug()
    await stack.tick()
    assert stack.runtime.store.dashboard()[1][0]["id"] == before
    assert (
        sum(
            note.get("title") == "Dacia Spring aangesloten"
            for note in stack.ha.notifications["mobile_app_alice"]
        )
        == 1
    )
