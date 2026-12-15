import os
from pathlib import Path

import uvicorn

if __name__ == "__main__":
    os.umask(0o077)
    data = Path(os.getenv("EVCCSC_DATA", "/data"))
    data.mkdir(parents=True, exist_ok=True)
    in_supervisor = bool(os.getenv("SUPERVISOR_TOKEN"))
    uvicorn.run(
        "companion.app:app",
        host="0.0.0.0" if in_supervisor else "127.0.0.1",
        port=8099,
        workers=1,
        proxy_headers=False,
        access_log=False,
    )
