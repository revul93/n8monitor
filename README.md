# n8monitor

A single-host network ping monitoring system for Ubuntu 24.04.

**Features:**
- Local ping monitoring via `/bin/ping` (no root required)
- SQLite storage with WAL mode
- FastAPI backend with full history/series/alert APIs
- React dashboard — Realtime status + History charts
- Email alerts (SMTP/STARTTLS) with dedup/cooldown
- Two systemd services: poller + API

---

## Architecture

```
/opt/n8monitor/          Application code
/etc/n8monitor/          config.yaml + optional env file
/var/lib/n8monitor/      SQLite database

Services:
  n8monitor-poller  (Python, polls targets every N seconds)
  n8monitor-api     (uvicorn/FastAPI, serves API + React SPA)
```

**Why `/bin/ping` instead of raw Python ICMP?**  
Raw ICMP sockets require `CAP_NET_RAW`. Granting it to the Python interpreter
binary via `setcap` affects all Python processes system-wide and breaks across
interpreter upgrades. `/bin/ping` already has the required capability set by the
OS (`cap_net_raw+ep`), so it's the cleanest approach for a non-root service user.

**DNS caching:** Hostnames are resolved each poll cycle using an in-process TTL
cache (`dns_cache_ttl_seconds`). This avoids a DNS lookup on every single packet
while still re-resolving within the configured window.

---

## Quick Install (Ubuntu 24.04)

```bash
# Clone or copy the repo to /tmp/n8monitor, then:
sudo bash /tmp/n8monitor/deploy/install.sh
```

### Manual step-by-step

```bash
# 1. System packages
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip iputils-ping sqlite3

# 2. Service user
sudo useradd --system --no-create-home --shell /sbin/nologin n8monitor

# 3. Directories
sudo mkdir -p /opt/n8monitor /etc/n8monitor /var/lib/n8monitor

# 4. Copy code
sudo cp -r poller server /opt/n8monitor/
# Build React and copy dist:
cd web && npm install && npm run build
sudo mkdir -p /opt/n8monitor/web
sudo cp -r web/dist /opt/n8monitor/web/

# 5. Python venv
sudo python3 -m venv /opt/n8monitor/venv
sudo /opt/n8monitor/venv/bin/pip install fastapi "uvicorn[standard]" pyyaml

# 6. Config
sudo cp deploy/config.yaml /etc/n8monitor/config.yaml
sudo chmod 640 /etc/n8monitor/config.yaml
# Edit targets, SMTP settings, etc.

# Optional: create /etc/n8monitor/env with secrets
# SMTP_USER=user@example.com
# SMTP_PASS=secret

# 7. Set ownership
sudo chown -R n8monitor:n8monitor /opt/n8monitor /etc/n8monitor /var/lib/n8monitor

# 8. Initialize DB
sudo -u n8monitor /opt/n8monitor/venv/bin/python -c "
import sys; sys.path.insert(0,'/opt/n8monitor')
from poller.config import load_config, get_db_path
from poller.db import init_db
cfg = load_config('/etc/n8monitor/config.yaml')
init_db(get_db_path(cfg))
"

# 9. Install systemd units
sudo cp deploy/n8monitor-poller.service /etc/systemd/system/
sudo cp deploy/n8monitor-api.service    /etc/systemd/system/
sudo systemctl daemon-reload

# 10. Enable and start
sudo systemctl enable --now n8monitor-poller n8monitor-api
```

---

## Configuration

Edit `/etc/n8monitor/config.yaml`:

```yaml
project:
  name: n8monitor

server:
  bind_host: 0.0.0.0
  port: 8080

storage:
  sqlite_path: /var/lib/n8monitor/n8monitor.db

polling:
  interval_seconds: 10    # How often to ping (seconds)
  ping_count: 3           # Packets per ping run
  timeout_seconds: 2      # Per-packet timeout
  retention_days: 30      # Auto-delete data older than N days
  dns_cache_ttl_seconds: 60

targets:
  - name: gw_isp1
    host: 1.1.1.1
  - name: gw_isp2
    host: 8.8.8.8
  - name: gw_core
    host: 9.9.9.9

alerting:
  enabled: true
  send_recovery: true
  cooldown_seconds: 900      # Min seconds between repeated alerts
  rules:
    - name: down_3x
      type: consecutive_failures_gte
      value: 3
    - name: loss_50
      type: loss_pct_gte
      value: 50
    - name: rtt_200
      type: rtt_avg_ms_gte
      value: 200
  email:
    smtp_host: smtp.example.com
    smtp_port: 587
    starttls: true
    username: ${SMTP_USER}   # Read from /etc/n8monitor/env or environment
    password: ${SMTP_PASS}
    from: n8monitor@example.com
    to:
      - netops@example.com
```

### Environment variable substitution

Values like `${SMTP_PASS}` are replaced from the environment at startup.  
Use `/etc/n8monitor/env` (referenced by `EnvironmentFile` in the systemd units):

```bash
# /etc/n8monitor/env
SMTP_USER=myuser@example.com
SMTP_PASS=mysecretpassword
```

---

## Systemd service management

```bash
# Status
systemctl status n8monitor-poller n8monitor-api

# Logs (follow)
journalctl -u n8monitor-poller -f
journalctl -u n8monitor-api -f

# Restart
systemctl restart n8monitor-poller
systemctl restart n8monitor-api

# Stop
systemctl stop n8monitor-poller n8monitor-api

# Disable on boot
systemctl disable n8monitor-poller n8monitor-api
```

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/health` | Health check |
| GET | `/api/config` | Config (no secrets) |
| GET | `/api/latest` | Latest ping per target + active alerts |
| GET | `/api/history/pings` | Ping samples with filters |
| GET | `/api/history/pings/series` | Aggregated time-series for charts |
| GET | `/api/history/alerts` | Alert events |

### Query parameters

**`/api/history/pings`**
- `target` — filter by target name
- `from` / `to` — Unix epoch seconds
- `failures_only=true`
- `limit` (default 1000, max 10000)

**`/api/history/pings/series`**
- `target`, `from`, `to`
- `bucket` — aggregation window in seconds (default 60)

**`/api/history/alerts`**
- `target`, `from`, `to`
- `limit` (default 500)

### curl examples

```bash
# Health check
curl http://localhost:8080/api/health

# Latest status
curl http://localhost:8080/api/latest | python3 -m json.tool

# Last hour of pings for gw_isp1
FROM=$(date -d '1 hour ago' +%s)
TO=$(date +%s)
curl "http://localhost:8080/api/history/pings?target=gw_isp1&from=${FROM}&to=${TO}"

# 5-minute bucketed series
curl "http://localhost:8080/api/history/pings/series?target=gw_isp1&from=${FROM}&to=${TO}&bucket=300"

# Recent alert events
curl "http://localhost:8080/api/history/alerts"
```

---

## Running locally (without systemd)

```bash
# Install Python deps
python3 -m venv /tmp/n8venv
/tmp/n8venv/bin/pip install fastapi "uvicorn[standard]" pyyaml

# Create a local config
mkdir -p /tmp/n8monitor
cat > /tmp/n8monitor/config.yaml << 'EOF'
storage:
  sqlite_path: /tmp/n8monitor/n8monitor.db
targets:
  - name: cloudflare
    host: 1.1.1.1
  - name: google
    host: 8.8.8.8
alerting:
  enabled: false
EOF

# Start poller (terminal 1)
N8MONITOR_CONFIG=/tmp/n8monitor/config.yaml \
    /tmp/n8venv/bin/python -m poller.poller

# Start API (terminal 2)
N8MONITOR_CONFIG=/tmp/n8monitor/config.yaml \
    /tmp/n8venv/bin/uvicorn server.main:app --host 0.0.0.0 --port 8080

# Open dashboard at http://localhost:8080
```

---

## Validate DB writes

```bash
sqlite3 /var/lib/n8monitor/n8monitor.db \
  "SELECT ts, target_name, success, rtt_avg_ms, loss_pct FROM ping_samples ORDER BY ts DESC LIMIT 20;"
```

## Test alerting

Add an unreachable target to `/etc/n8monitor/config.yaml`:

```yaml
targets:
  - name: unreachable
    host: 192.0.2.1    # TEST-NET, not routable
```

And a quick-trigger rule:

```yaml
alerting:
  enabled: true
  rules:
    - name: down_1x
      type: consecutive_failures_gte
      value: 1
```

Then watch alert events:

```bash
sqlite3 /var/lib/n8monitor/n8monitor.db \
  "SELECT ts, target_name, rule_name, event_type FROM alert_events ORDER BY ts DESC LIMIT 10;"
```

---

## Repository layout

```
n8monitor/
├── poller/
│   ├── __init__.py
│   ├── config.py       Config loader + env var substitution
│   ├── db.py           SQLite layer (WAL, schema, queries)
│   ├── ping.py         /bin/ping wrapper + result parsing
│   ├── alerting.py     Alert rule engine + email
│   └── poller.py       Main loop (systemd service)
├── server/
│   ├── __init__.py
│   └── main.py         FastAPI app (API + SPA)
├── web/
│   ├── src/
│   │   ├── pages/
│   │   │   ├── Realtime.jsx   Status tiles + live charts
│   │   │   └── History.jsx    Filters + historical charts + tables
│   │   ├── App.jsx
│   │   ├── api.js
│   │   ├── main.jsx
│   │   └── index.css
│   ├── package.json
│   └── vite.config.js
├── deploy/
│   ├── config.yaml             Sample configuration
│   ├── n8monitor-poller.service  systemd unit (poller)
│   ├── n8monitor-api.service     systemd unit (API)
│   └── install.sh              Automated install script
├── requirements.txt
└── README.md
```
