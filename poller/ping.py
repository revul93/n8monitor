"""
Ping implementation for n8monitor.

Uses subprocess /bin/ping for reliability on Ubuntu 24.04 without elevated permissions.

Why not raw-socket ICMP in Python?
Raw ICMP sockets require CAP_NET_RAW or root on Linux. While setcap can grant this
to the Python interpreter binary, it has system-wide effects (all Python processes
gain the capability) and is fragile across interpreter upgrades. Using /bin/ping
(which already has the setuid/capabilities set by the OS) is the cleanest, most
maintainable approach for a non-root service user.

DNS caching: Each ping call resolves the hostname via /bin/ping itself. An optional
in-process DNS cache (TTL-based) is maintained to avoid repeated lookups within a
short window; /bin/ping still receives the cached IP so the OS resolver is bypassed
during the TTL window.
"""
from __future__ import annotations

import logging
import re
import shlex
import socket
import subprocess
import time
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)

# Regex patterns to parse Linux ping output
_SUMMARY_RE = re.compile(
    r"(\d+) packets transmitted,\s*(\d+) (?:packets )?received"
)
_LOSS_RE = re.compile(r"([\d.]+)% packet loss")
_RTT_RE = re.compile(
    r"rtt min/avg/max/mdev = ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)"
)


@dataclass
class PingResult:
    success: bool
    sent: int
    received: int
    loss_pct: float
    rtt_min_ms: Optional[float]
    rtt_avg_ms: Optional[float]
    rtt_max_ms: Optional[float]
    error: Optional[str] = None
    raw_text: Optional[str] = None


# Simple DNS cache: {hostname: (ip, expire_ts)}
_dns_cache: dict[str, tuple[str, float]] = {}


def resolve_host(host: str, ttl_seconds: int = 60) -> str:
    """Resolve hostname to IP with a simple TTL cache. Returns original value for IPs."""
    now = time.monotonic()
    entry = _dns_cache.get(host)
    if entry and entry[1] > now:
        return entry[0]
    try:
        ip = socket.gethostbyname(host)
        _dns_cache[host] = (ip, now + ttl_seconds)
        return ip
    except socket.gaierror as exc:
        logger.warning("DNS resolution failed for %s: %s", host, exc)
        return host  # fall back to the original; ping will fail with an error


def ping(
    host: str,
    count: int = 3,
    timeout_seconds: int = 2,
    dns_cache_ttl: int = 60,
) -> PingResult:
    """
    Ping a host using /bin/ping and parse the results.
    Returns a PingResult with all metrics populated.
    """
    resolved = resolve_host(host, dns_cache_ttl)

    cmd = [
        "/bin/ping",
        "-c", str(count),
        "-W", str(timeout_seconds),
        "-n",           # no DNS reverse lookup in output
        resolved,
    ]

    raw_text: Optional[str] = None
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_seconds * count + 5,
        )
        raw_text = result.stdout + result.stderr
    except subprocess.TimeoutExpired as exc:
        logger.warning("ping timed out for host %s: %s", host, exc)
        return PingResult(
            success=False,
            sent=count,
            received=0,
            loss_pct=100.0,
            rtt_min_ms=None,
            rtt_avg_ms=None,
            rtt_max_ms=None,
            error=f"timeout: {exc}",
            raw_text=None,
        )
    except FileNotFoundError:
        logger.error("/bin/ping not found")
        return PingResult(
            success=False,
            sent=count,
            received=0,
            loss_pct=100.0,
            rtt_min_ms=None,
            rtt_avg_ms=None,
            rtt_max_ms=None,
            error="/bin/ping not found",
            raw_text=None,
        )

    return _parse_ping_output(raw_text, count)


def _parse_ping_output(raw_text: str, expected_count: int) -> PingResult:
    sent = expected_count
    received = 0
    loss_pct = 100.0
    rtt_min = rtt_avg = rtt_max = None
    error: Optional[str] = None

    summary_m = _SUMMARY_RE.search(raw_text)
    if summary_m:
        sent = int(summary_m.group(1))
        received = int(summary_m.group(2))

    loss_m = _LOSS_RE.search(raw_text)
    if loss_m:
        loss_pct = float(loss_m.group(1))

    rtt_m = _RTT_RE.search(raw_text)
    if rtt_m:
        rtt_min = float(rtt_m.group(1))
        rtt_avg = float(rtt_m.group(2))
        rtt_max = float(rtt_m.group(3))

    if not summary_m:
        error = raw_text.strip()[:256] if raw_text else "no output from ping"

    success = received > 0

    return PingResult(
        success=success,
        sent=sent,
        received=received,
        loss_pct=loss_pct,
        rtt_min_ms=rtt_min,
        rtt_avg_ms=rtt_avg,
        rtt_max_ms=rtt_max,
        error=error if not success else None,
        raw_text=raw_text[:512] if raw_text else None,
    )
