import asyncio
import ipaddress
import re
from typing import Literal

import httpx
from pydantic import BaseModel

from .config import Connection
from .integrations import EVCC, IntegrationError, Snapshot, Trace, object_value

KNOWN_EVCC_APPS = ("49686a9f_evcc", "49686a9f_evcc-nightly")
EVCC_APP = re.compile(r"[a-z0-9]+_evcc(?:-nightly)?")
COMPANION_APP = re.compile(r"[a-z0-9]+_evcc_smart_companion")


async def companion_panel(token: str, transport: httpx.AsyncBaseTransport | None = None) -> str:
    async with httpx.AsyncClient(
        base_url="http://supervisor",
        headers={"Authorization": f"Bearer {token}"},
        timeout=3,
        follow_redirects=False,
        trust_env=False,
        transport=transport,
    ) as client:
        try:
            response = await client.get("/addons/self/info")
            data = object_value(object_value(response.json()).get("data")) if response.is_success else {}
        except (httpx.HTTPError, ValueError):
            return ""
    slug = data.get("slug")
    return f"/app/{slug}" if isinstance(slug, str) and COMPANION_APP.fullmatch(slug) else ""


class DetectedEVCC(BaseModel):
    slug: str
    name: str
    status: Literal["available", "auth_required", "unreachable", "stopped"]
    url: str | None = None
    version: str | None = None
    writable: bool | None = None


def _host_address(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        address = ipaddress.ip_interface(value).ip
    except ValueError:
        return None
    if address.is_loopback or address.is_unspecified or address.is_link_local:
        return None
    return str(address)


def _candidate_urls(app: dict, network: dict) -> list[str]:
    port = app.get("ingress_port") or 7070
    if type(port) is not int or not 1 <= port <= 65535:
        return []
    hosts = []
    hostname = app.get("hostname")
    if isinstance(hostname, str) and re.fullmatch(r"[a-zA-Z0-9_.-]+", hostname):
        hosts.append(hostname.replace("_", "-"))
    if app.get("host_network") is not False or not hosts:
        # The host-network add-on shares the Docker host's bridge gateway and LAN interfaces.
        hosts = [_host_address(object_value(network.get("docker")).get("gateway")), "homeassistant", *hosts]
        for interface in network.get("interfaces") or []:
            for family in ("ipv4", "ipv6"):
                addresses = object_value(object_value(interface).get(family)).get("address") or []
                hosts.extend(_host_address(address) for address in addresses)
    return [str(httpx.URL(scheme="http", host=host, port=port)) for host in dict.fromkeys(hosts) if host][:12]


async def discover_evcc(
    token: str,
    trace: Trace,
    *,
    supervisor_transport: httpx.AsyncBaseTransport | None = None,
    evcc_transport: httpx.AsyncBaseTransport | None = None,
) -> list[DetectedEVCC]:
    if not token:
        return []
    async with httpx.AsyncClient(
        base_url="http://supervisor",
        headers={"Authorization": f"Bearer {token}"},
        timeout=3,
        follow_redirects=False,
        trust_env=False,
        transport=supervisor_transport,
    ) as client:

        async def get(path: str) -> dict:
            try:
                reply = await client.get(path)
                return object_value(object_value(reply.json()).get("data")) if reply.is_success else {}
            except (httpx.HTTPError, ValueError):
                return {}

        overview, network = await asyncio.gather(get("/supervisor/info"), get("/network/info"))
        listed = {
            entry["slug"]: entry
            for entry in overview.get("addons") or []
            if isinstance(entry, dict)
            and isinstance(entry.get("slug"), str)
            and EVCC_APP.fullmatch(entry["slug"])
        }
        # The app details are available to the default role even if the overview omits its legacy list.
        slugs = list(dict.fromkeys((*KNOWN_EVCC_APPS, *listed)))[:8]
        details = await asyncio.gather(*(get(f"/addons/{slug}/info") for slug in slugs))

    async def probe(url: str) -> Snapshot | IntegrationError:
        adapter = EVCC(Connection(url=url), trace, evcc_transport)
        try:
            return await adapter.state()
        except IntegrationError as error:
            return error
        finally:
            await adapter.close()

    async def detect(slug: str, app: dict) -> DetectedEVCC:
        name = app.get("name")
        base = DetectedEVCC(
            slug=slug,
            name=name if isinstance(name, str) and name else "EVCC",
            status="unreachable",
        )
        if app.get("state") == "stopped":
            return base.model_copy(update={"status": "stopped"})
        if app.get("state") not in {"started", "running"}:
            return base
        urls = _candidate_urls(app, network)
        results = await asyncio.gather(*(probe(url) for url in urls))
        auth_url = None
        for url, result in zip(urls, results, strict=True):
            if not isinstance(result, IntegrationError):
                return base.model_copy(
                    update={
                        "status": "available",
                        "url": url,
                        "version": result.version,
                        "writable": result.writable,
                    }
                )
            if result.code == "evcc_auth" and auth_url is None:
                auth_url = url
        if auth_url:
            return base.model_copy(update={"status": "auth_required", "url": auth_url})
        return base

    return await asyncio.gather(
        *(
            detect(slug, listed.get(slug, {}) | app)
            for slug, app in zip(slugs, details, strict=True)
            if app or slug in listed
        )
    )
