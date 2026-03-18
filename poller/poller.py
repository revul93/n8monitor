"""
Main poller loop for n8monitor.
Runs as a long-lived systemd service.
Monotonic-clock scheduling, graceful SIGTERM shutdown, retention cleanup.
"""
from __future__ import annotations

import logging
import signal
import sys
import time
import os

from . import db as database
from .alerting import process_alerts
from .config import get_alerting, get_db_path, get_polling, load_config
from .ping import ping

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("n8monitor.poller")

_SHUTDOWN = False
_LAST_CLEANUP_TS: float = 0.0
_CLEANUP_INTERVAL = 3600.0  # hourly


def _handle_sigterm(signum: int, frame) -> None:  # noqa: ANN001
    global _SHUTDOWN
    logger.info("Received SIGTERM, shutting down gracefully...")
    _SHUTDOWN = True


def run_once(db_path: str, targets: list, polling_cfg: dict, alerting_cfg: dict) -> None:
    """Run one poll cycle across all targets."""
    ping_count = polling_cfg.get("ping_count", 3)
    timeout = polling_cfg.get("timeout_seconds", 2)
    dns_ttl = polling_cfg.get("dns_cache_ttl_seconds", 60)
    now_ts = int(time.time())

    for target in targets:
        name = target["name"]
        host = target["host"]
        logger.info("Pinging %s (%s)", name, host)
        result = ping(host, count=ping_count, timeout_seconds=timeout, dns_cache_ttl=dns_ttl)

        sample = {
            "ts": now_ts,
            "target_name": name,
            "target_host": host,
            "success": int(result.success),
            "sent": result.sent,
            "received": result.received,
            "loss_pct": result.loss_pct,
            "rtt_min_ms": result.rtt_min_ms,
            "rtt_avg_ms": result.rtt_avg_ms,
            "rtt_max_ms": result.rtt_max_ms,
            "error": result.error,
            "raw_text": result.raw_text,
        }
        database.insert_ping_sample(db_path, sample)
        logger.info(
            "  %s success=%s loss=%.0f%% rtt_avg=%s ms",
            name,
            result.success,
            result.loss_pct,
            result.rtt_avg_ms,
        )

        process_alerts(db_path, alerting_cfg, name, sample)


def maybe_cleanup(db_path: str, retention_days: int) -> None:
    global _LAST_CLEANUP_TS
    now = time.monotonic()
    if now - _LAST_CLEANUP_TS >= _CLEANUP_INTERVAL:
        database.delete_old_ping_samples(db_path, retention_days)
        _LAST_CLEANUP_TS = now


def main() -> None:
    global _SHUTDOWN

    signal.signal(signal.SIGTERM, _handle_sigterm)
    signal.signal(signal.SIGINT, _handle_sigterm)

    config_path = os.environ.get("N8MONITOR_CONFIG", "/etc/n8monitor/config.yaml")
    logger.info("Loading config from %s", config_path)
    cfg = load_config(config_path)

    db_path = get_db_path(cfg)
    polling_cfg = get_polling(cfg)
    alerting_cfg = get_alerting(cfg)
    targets = cfg.get("targets", [])
    interval = polling_cfg.get("interval_seconds", 10)
    retention_days = polling_cfg.get("retention_days", 30)

    logger.info("Initializing database at %s", db_path)
    database.init_db(db_path)

    logger.info(
        "Starting poller: %d targets, interval=%ds", len(targets), interval
    )

    next_tick = time.monotonic()

    while not _SHUTDOWN:
        cycle_start = time.monotonic()
        try:
            run_once(db_path, targets, polling_cfg, alerting_cfg)
            maybe_cleanup(db_path, retention_days)
        except Exception as exc:
            logger.error("Poll cycle error: %s", exc, exc_info=True)

        next_tick += interval
        sleep_time = next_tick - time.monotonic()
        if sleep_time > 0:
            time.sleep(sleep_time)
        else:
            # We're behind; skip ticks and re-align
            logger.warning("Poll cycle took longer than interval; re-aligning")
            next_tick = time.monotonic() + interval

    logger.info("Poller stopped.")


if __name__ == "__main__":
    main()
