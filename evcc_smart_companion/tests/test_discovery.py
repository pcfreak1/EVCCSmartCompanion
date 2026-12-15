import httpx
import pytest

from companion.config import Connection
from companion.runtime import Runtime
from companion.supervisor import companion_panel


@pytest.mark.parametrize(
    ("slug", "expected"),
    [
        ("af1d031b_evcc_smart_companion", "/app/af1d031b_evcc_smart_companion"),
        ("local_evcc_smart_companion", "/app/local_evcc_smart_companion"),
        ("//other-host", ""),
    ],
)
async def test_notification_link_uses_the_installed_app_slug(slug, expected):
    def supervisor(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://supervisor/addons/self/info"
        assert request.headers["Authorization"] == "Bearer test-supervisor"
        return httpx.Response(200, json={"data": {"slug": slug}})

    assert await companion_panel("test-supervisor", httpx.MockTransport(supervisor)) == expected


async def test_default_role_detects_evcc_on_the_supervisor_bridge_without_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "test-supervisor")
    slug = "49686a9f_evcc"
    supervisor_calls = []
    evcc_calls = []

    def supervisor(request: httpx.Request) -> httpx.Response:
        supervisor_calls.append(request.url.path)
        assert request.method == "GET"
        assert request.headers["Authorization"] == "Bearer test-supervisor"
        fixtures = {
            "/supervisor/info": {},
            "/network/info": {"docker": {"gateway": "172.30.32.1"}},
            f"/addons/{slug}/info": {"name": "evcc", "state": "started", "host_network": True},
        }
        data = fixtures.get(request.url.path)
        return httpx.Response(200, json={"data": data}) if data is not None else httpx.Response(404)

    def evcc(request: httpx.Request) -> httpx.Response:
        evcc_calls.append((request.method, request.url.host, request.url.path))
        assert request.headers.get("Authorization") is None
        if request.url.host == "172.30.32.1" and request.url.path == "/api/state":
            return httpx.Response(200, json={"version": "0.321.0", "loadpoints": []})
        # EVCC's admin session status returns 501 before an admin password is configured.
        return httpx.Response(501 if request.url.path == "/api/auth/status" else 404)

    runtime = Runtime(
        tmp_path / "discovery.sqlite",
        evcc_transport=httpx.MockTransport(evcc),
        supervisor_transport=httpx.MockTransport(supervisor),
    )
    try:
        (detected,) = await runtime.discover()
        assert detected.slug == slug
        assert detected.status == "available"
        assert detected.url == "http://172.30.32.1:7070"
        assert detected.writable is True
        assert "/addons" not in supervisor_calls
        result = await runtime.test_evcc(Connection(url=detected.url))
        assert result["snapshot"].version == "0.321.0"
        assert result["authenticated"] is None
        assert all(method == "GET" and path == "/api/state" for method, _, path in evcc_calls)
        assert runtime.settings.connection.url == ""
    finally:
        await runtime.stop()


@pytest.mark.parametrize(
    ("state", "http_status", "status", "url"),
    [
        ("started", 401, "auth_required", "http://custom-evcc:8181"),
        ("started", 503, "unreachable", None),
        ("stopped", None, "stopped", None),
    ],
)
async def test_discovered_app_retains_status_for_manual_setup(
    tmp_path, monkeypatch, state, http_status, status, url
):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "test-supervisor")
    slug = "custom_evcc"

    def supervisor(request: httpx.Request) -> httpx.Response:
        fixtures = {
            "/supervisor/info": {"addons": [{"slug": slug, "state": state}]},
            "/network/info": {},
            f"/addons/{slug}/info": {
                "name": "EVCC",
                "hostname": slug,
                "host_network": False,
                "ingress_port": 8181,
            },
        }
        data = fixtures.get(request.url.path)
        return httpx.Response(200, json={"data": data}) if data is not None else httpx.Response(404)

    def evcc(request: httpx.Request) -> httpx.Response:
        assert http_status is not None, "Stopped apps should not be probed"
        assert str(request.url) == "http://custom-evcc:8181/api/state"
        return httpx.Response(http_status)

    runtime = Runtime(
        tmp_path / "discovery.sqlite",
        evcc_transport=httpx.MockTransport(evcc),
        supervisor_transport=httpx.MockTransport(supervisor),
    )
    try:
        (detected,) = await runtime.discover()
        assert (detected.slug, detected.status, detected.url) == (slug, status, url)
    finally:
        await runtime.stop()
