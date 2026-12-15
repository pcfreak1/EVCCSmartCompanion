"""Run three loopback-only applications with fictional data."""

import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from fastapi import Header, HTTPException

from companion.app import create_app
from companion.config import Settings
from companion.runtime import Runtime
from tests.mocks import MOCK_TOKEN, MockEVCC, MockHA

ROOT = Path(__file__).resolve().parents[1]


class Server(uvicorn.Server):
    # The companion server owns Ctrl+C. Mock servers run inside its process.
    def capture_signals(self):
        from contextlib import nullcontext

        return nullcontext()


async def run(path: Path):
    os.environ.update(EVCCSC_DEV="1", EVCCSC_HA_URL="http://127.0.0.1:8123", EVCCSC_HA_TOKEN=MOCK_TOKEN)
    evcc, ha = MockEVCC(), MockHA()
    runtime = Runtime(path / "companion.sqlite")
    settings = Settings.model_validate_json((ROOT / "examples" / "demo.json").read_text(encoding="utf-8-sig"))
    with runtime.store.transaction() as connection:
        runtime.store.save_settings(connection, settings)
    await runtime.stop()
    runtime = Runtime(path / "companion.sqlite")
    evcc.plug(1, "dacia")
    evcc.points[0].update(charging=True, chargePower=2100, sessionEnergy=1200)
    evcc.plug(2, "peugeot")
    mocks = [
        Server(
            uvicorn.Config(
                evcc.app,
                host="127.0.0.1",
                port=7070,
                proxy_headers=False,
                access_log=False,
                timeout_graceful_shutdown=1,
            )
        ),
        Server(
            uvicorn.Config(
                ha.app,
                host="127.0.0.1",
                port=8123,
                proxy_headers=False,
                access_log=False,
                timeout_graceful_shutdown=1,
            )
        ),
    ]
    tasks = [asyncio.create_task(server.serve()) for server in mocks]
    try:
        for _ in range(100):
            if all(server.started for server in mocks):
                break
            await asyncio.sleep(0.05)
        else:
            raise RuntimeError("Could not start both mock servers")
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(runtime),
                host="127.0.0.1",
                port=8099,
                proxy_headers=False,
                access_log=False,
                timeout_graceful_shutdown=2,
            )
        )
        shutdown_token = os.getenv("EVCCSC_TEST_SHUTDOWN")
        if shutdown_token:

            async def stop(x_mock_token: str = Header("")):
                if x_mock_token != shutdown_token:
                    raise HTTPException(403)
                server.should_exit = True
                return {"stopping": True}

            ha.app.post("/mock/shutdown")(stop)
        await server.serve()
    finally:
        for server in mocks:
            server.should_exit = True
        await asyncio.gather(*tasks, return_exceptions=True)


if __name__ == "__main__":
    with TemporaryDirectory() as temporary:
        asyncio.run(run(Path(temporary)))
