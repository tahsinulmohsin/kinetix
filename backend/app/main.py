from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .db import close_db, init_db
from .routes import activity, auth_routes, bandwidth, blocking, devices, events_settings, overview
from .workers.adguard import adguard_loop
from .workers.bandwidth import bandwidth_loop
from .workers.discovery import discovery_loop
from .workers.docker_mon import docker_loop
from .workers.host_vitals import host_vitals_loop
from .workers.isp import isp_loop
from .workers.speedtest import speedtest_loop
from .workers.telemetry import telemetry_loop

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("netmon")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    tasks = [
        asyncio.create_task(discovery_loop(), name="discovery"),
        asyncio.create_task(adguard_loop(), name="adguard"),
        asyncio.create_task(telemetry_loop(), name="telemetry"),
        asyncio.create_task(docker_loop(), name="docker"),
        asyncio.create_task(bandwidth_loop(), name="bandwidth"),
        asyncio.create_task(isp_loop(), name="isp"),
        asyncio.create_task(speedtest_loop(), name="speedtest"),
        asyncio.create_task(host_vitals_loop(), name="host_vitals"),
    ]
    logger.info("Kinetix started on %s:%s", settings.app_host, settings.app_port)
    try:
        yield
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await close_db()
        logger.info("Kinetix stopped")


app = FastAPI(title="Kinetix", version="1.2.2", lifespan=lifespan)

# Security headers middleware
@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


app.include_router(auth_routes.router)
app.include_router(overview.router)
app.include_router(bandwidth.router)
app.include_router(devices.router)
app.include_router(activity.router)
app.include_router(blocking.router)
app.include_router(events_settings.router)

static_dir = settings.static_dir
assets_dir = os.path.join(static_dir, "assets")
if os.path.isdir(assets_dir):
    app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")


@app.api_route("/{full_path:path}", methods=["GET", "HEAD"])
async def serve_spa(full_path: str):
    if full_path.startswith("api/") or full_path.startswith("ws/"):
        raise HTTPException(status_code=404, detail="Not found")
    candidate = os.path.join(static_dir, full_path)
    if full_path and os.path.isfile(candidate):
        return FileResponse(candidate)
    index_path = os.path.join(static_dir, "index.html")
    if os.path.isfile(index_path):
        return FileResponse(index_path)
    return JSONResponse({"status": "ok", "message": "Frontend build not found at /app/static"})
