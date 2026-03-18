"""
FastAPI backend for n8monitor.
Serves JSON APIs and React static files.
"""
from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from poller import db as database
from poller.config import (
    get_alerting,
    get_db_path,
    get_polling,
    get_server,
    load_config,
    sanitize_config,
)

logger = logging.getLogger(__name__)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

_CONFIG_PATH = os.environ.get("N8MONITOR_CONFIG", "/etc/n8monitor/config.yaml")
_cfg: dict = {}
_db_path: str = ""

app = FastAPI(title="n8monitor API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _startup() -> None:
    global _cfg, _db_path
    _cfg = load_config(_CONFIG_PATH)
    _db_path = get_db_path(_cfg)
    database.init_db(_db_path)
    logger.info("API server started. DB: %s", _db_path)


# ──────────────────────────── API routes ────────────────────────────


@app.get("/api/health")
def health():
    return {"status": "ok", "ts": int(time.time())}


@app.get("/api/config")
def config_endpoint():
    return sanitize_config(_cfg)


@app.get("/api/latest")
def latest():
    rows = database.get_latest_per_target(_db_path)
    active_alerts = database.get_active_alerts(_db_path)
    active_set: set[tuple[str, str]] = {
        (a["target_name"], a["rule_name"]) for a in active_alerts
    }

    result = []
    for row in rows:
        target_name = row["target_name"]
        active_rules = [
            rule for (tn, rule) in active_set if tn == target_name
        ]
        result.append({**row, "active_alert_rules": active_rules})
    return result


@app.get("/api/history/pings")
def history_pings(
    target: Optional[str] = Query(None),
    from_ts: Optional[int] = Query(None, alias="from"),
    to_ts: Optional[int] = Query(None, alias="to"),
    failures_only: bool = Query(False),
    limit: int = Query(1000, ge=1, le=10000),
):
    return database.get_ping_history(
        _db_path, target, from_ts, to_ts, failures_only, limit
    )


@app.get("/api/history/pings/series")
def history_pings_series(
    target: Optional[str] = Query(None),
    from_ts: Optional[int] = Query(None, alias="from"),
    to_ts: Optional[int] = Query(None, alias="to"),
    bucket: int = Query(60, ge=10, le=86400),
):
    return database.get_ping_series(_db_path, target, from_ts, to_ts, bucket)


@app.get("/api/history/alerts")
def history_alerts(
    target: Optional[str] = Query(None),
    from_ts: Optional[int] = Query(None, alias="from"),
    to_ts: Optional[int] = Query(None, alias="to"),
    limit: int = Query(500, ge=1, le=5000),
):
    return database.get_alert_events(_db_path, target, from_ts, to_ts, limit)


# ──────────────────────── Static / SPA serving ────────────────────────

_WEB_DIST = Path(__file__).parent.parent / "web" / "dist"

if _WEB_DIST.exists():
    app.mount("/assets", StaticFiles(directory=str(_WEB_DIST / "assets")), name="assets")

    @app.get("/")
    def root():
        return FileResponse(str(_WEB_DIST / "index.html"))

    @app.get("/{full_path:path}")
    def spa_catch_all(full_path: str):
        # Serve index.html for all unmatched routes (SPA client-side routing)
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404)
        return FileResponse(str(_WEB_DIST / "index.html"))
else:
    @app.get("/")
    def root_no_ui():
        return {"message": "n8monitor API running. Build the React app to enable the dashboard."}


def main() -> None:
    import uvicorn
    server_cfg = get_server(_cfg if _cfg else load_config(_CONFIG_PATH))
    uvicorn.run(
        "server.main:app",
        host=server_cfg.get("bind_host", "0.0.0.0"),
        port=int(server_cfg.get("port", 8080)),
        log_level="info",
    )


if __name__ == "__main__":
    main()
