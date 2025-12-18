from __future__ import annotations

import os

import uvicorn


def main() -> None:
    host = os.getenv("MONITOR_HOST", "0.0.0.0")
    port = int(os.getenv("MONITOR_PORT", "9090"))

    # Import path points at the FastAPI `app` object.
    uvicorn.run("monitor.app:app", host=host, port=port)
