"""
Configuration loader for n8monitor.
Reads /etc/n8monitor/config.yaml (or path from N8MONITOR_CONFIG env var).
Supports ${ENV_VAR} substitution in string values.
"""
from __future__ import annotations

import os
import re
import logging
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = "/etc/n8monitor/config.yaml"
ENV_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _substitute_env_vars(value: Any) -> Any:
    """Recursively substitute ${VAR} placeholders with environment variables."""
    if isinstance(value, str):
        def replacer(m: re.Match) -> str:
            var_name = m.group(1)
            env_val = os.environ.get(var_name)
            if env_val is None:
                logger.warning("Environment variable %s not set; leaving placeholder", var_name)
                return m.group(0)
            return env_val
        return ENV_VAR_RE.sub(replacer, value)
    if isinstance(value, dict):
        return {k: _substitute_env_vars(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute_env_vars(item) for item in value]
    return value


def load_config(path: str | None = None) -> dict:
    """Load and return the configuration dictionary."""
    config_path = path or os.environ.get("N8MONITOR_CONFIG", DEFAULT_CONFIG_PATH)
    config_file = Path(config_path)
    if not config_file.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with config_file.open("r") as fh:
        raw = yaml.safe_load(fh)

    if raw is None:
        raw = {}

    cfg = _substitute_env_vars(raw)
    _validate_config(cfg)
    return cfg


def _validate_config(cfg: dict) -> None:
    """Raise ValueError if required keys are missing."""
    targets = cfg.get("targets", [])
    if not isinstance(targets, list) or len(targets) == 0:
        raise ValueError("Config must define at least one target under 'targets'")
    for t in targets:
        if "name" not in t or "host" not in t:
            raise ValueError(f"Each target must have 'name' and 'host': {t}")


def get_db_path(cfg: dict) -> str:
    return cfg.get("storage", {}).get("sqlite_path", "/var/lib/n8monitor/n8monitor.db")


def get_polling(cfg: dict) -> dict:
    defaults = {
        "interval_seconds": 10,
        "ping_count": 3,
        "timeout_seconds": 2,
        "retention_days": 30,
        "dns_cache_ttl_seconds": 60,
    }
    polling = cfg.get("polling", {})
    defaults.update(polling)
    return defaults


def get_server(cfg: dict) -> dict:
    defaults = {"bind_host": "0.0.0.0", "port": 8080}
    server = cfg.get("server", {})
    defaults.update(server)
    return defaults


def get_alerting(cfg: dict) -> dict:
    defaults = {
        "enabled": False,
        "send_recovery": True,
        "cooldown_seconds": 900,
        "rules": [],
        "email": {},
    }
    alerting = cfg.get("alerting", {})
    defaults.update(alerting)
    return defaults


def sanitize_config(cfg: dict) -> dict:
    """Return config with secrets removed (for /api/config endpoint)."""
    import copy
    safe = copy.deepcopy(cfg)
    alerting = safe.get("alerting", {})
    email = alerting.get("email", {})
    email.pop("password", None)
    return safe
