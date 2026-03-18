"""
Alert engine for n8monitor.
Evaluates configured rules against ping results, manages state transitions,
and sends email notifications.
"""
from __future__ import annotations

import json
import logging
import smtplib
import time
from email.mime.text import MIMEText
from typing import Optional

from . import db as database

logger = logging.getLogger(__name__)

RULE_TYPES = {"consecutive_failures_gte", "loss_pct_gte", "rtt_avg_ms_gte"}


def evaluate_rule(rule: dict, sample: dict, consecutive_failures: int) -> bool:
    """Return True if the rule condition is met for the given sample."""
    rule_type = rule.get("type")
    value = rule.get("value", 0)

    if rule_type == "consecutive_failures_gte":
        return consecutive_failures >= value
    if rule_type == "loss_pct_gte":
        return sample.get("loss_pct", 0) >= value
    if rule_type == "rtt_avg_ms_gte":
        rtt = sample.get("rtt_avg_ms")
        return rtt is not None and rtt >= value
    logger.warning("Unknown rule type: %s", rule_type)
    return False


def process_alerts(
    db_path: str,
    alerting_cfg: dict,
    target_name: str,
    sample: dict,
) -> None:
    """
    Evaluate all alert rules for a given target's latest sample.
    Update state and send email if state transitions occur.
    """
    if not alerting_cfg.get("enabled", False):
        return

    rules = alerting_cfg.get("rules", [])
    cooldown = alerting_cfg.get("cooldown_seconds", 900)
    send_recovery = alerting_cfg.get("send_recovery", True)
    now = int(time.time())

    for rule in rules:
        rule_name = rule.get("name", "unnamed")
        state = database.get_alert_state(db_path, target_name, rule_name)
        if state is None:
            state = {
                "target_name": target_name,
                "rule_name": rule_name,
                "is_active": 0,
                "last_change_ts": None,
                "last_sent_ts": None,
                "consecutive_failures": 0,
            }

        # Track consecutive failures
        if sample.get("success", 0) == 0:
            consec = state["consecutive_failures"] + 1
        else:
            consec = 0
        state["consecutive_failures"] = consec

        condition_met = evaluate_rule(rule, sample, consec)
        was_active = bool(state.get("is_active", 0))

        if condition_met and not was_active:
            # Transition: inactive -> active (ALERT)
            state["is_active"] = 1
            state["last_change_ts"] = now
            _maybe_send_alert(
                db_path, alerting_cfg, target_name, rule_name, "ALERT",
                rule, sample, state, cooldown, now,
            )
        elif not condition_met and was_active:
            # Transition: active -> inactive (RECOVERED)
            state["is_active"] = 0
            state["last_change_ts"] = now
            if send_recovery:
                _maybe_send_alert(
                    db_path, alerting_cfg, target_name, rule_name, "RECOVERED",
                    rule, sample, state, cooldown, now,
                )

        database.upsert_alert_state(db_path, state)


def _maybe_send_alert(
    db_path: str,
    alerting_cfg: dict,
    target_name: str,
    rule_name: str,
    event_type: str,
    rule: dict,
    sample: dict,
    state: dict,
    cooldown: int,
    now: int,
) -> None:
    """Send alert email if not in cooldown window."""
    last_sent = state.get("last_sent_ts")
    if last_sent is not None and (now - last_sent) < cooldown:
        logger.info(
            "Alert suppressed by cooldown for %s/%s (%ds remaining)",
            target_name, rule_name, cooldown - (now - last_sent),
        )
        return

    details = {
        "rule": rule,
        "sample": {k: v for k, v in sample.items() if k != "raw_text"},
        "consecutive_failures": state.get("consecutive_failures", 0),
    }

    database.insert_alert_event(
        db_path,
        {
            "ts": now,
            "target_name": target_name,
            "rule_name": rule_name,
            "event_type": event_type,
            "details_json": json.dumps(details),
        },
    )

    email_cfg = alerting_cfg.get("email", {})
    if email_cfg.get("smtp_host"):
        try:
            _send_email(email_cfg, target_name, rule_name, event_type, details)
            state["last_sent_ts"] = now
        except Exception as exc:
            logger.error("Failed to send alert email: %s", exc)
    else:
        logger.info(
            "Alert %s for %s/%s (no SMTP configured)", event_type, target_name, rule_name
        )


def _send_email(
    email_cfg: dict,
    target_name: str,
    rule_name: str,
    event_type: str,
    details: dict,
) -> None:
    smtp_host = email_cfg["smtp_host"]
    smtp_port = int(email_cfg.get("smtp_port", 587))
    use_starttls = email_cfg.get("starttls", True)
    username = email_cfg.get("username")
    password = email_cfg.get("password")
    from_addr = email_cfg.get("from", "n8monitor@localhost")
    to_addrs = email_cfg.get("to", [])
    if isinstance(to_addrs, str):
        to_addrs = [to_addrs]

    if event_type == "ALERT":
        subject = f"[n8monitor] ALERT: {target_name} rule={rule_name}"
    else:
        subject = f"[n8monitor] RECOVERED: {target_name} rule={rule_name}"

    sample = details.get("sample", {})
    body_lines = [
        f"Event:  {event_type}",
        f"Target: {target_name}",
        f"Rule:   {rule_name}",
        "",
        "Metrics:",
        f"  success:    {sample.get('success')}",
        f"  loss_pct:   {sample.get('loss_pct')}%",
        f"  rtt_avg_ms: {sample.get('rtt_avg_ms')} ms",
        f"  consec_failures: {details.get('consecutive_failures')}",
        "",
        f"Rule definition: {json.dumps(details.get('rule', {}))}",
    ]
    body = "\n".join(body_lines)

    msg = MIMEText(body)
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = ", ".join(to_addrs)

    if use_starttls:
        smtp = smtplib.SMTP(smtp_host, smtp_port, timeout=10)
        smtp.starttls()
    else:
        smtp = smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=10)

    try:
        if username and password:
            smtp.login(username, password)
        smtp.sendmail(from_addr, to_addrs, msg.as_string())
        logger.info("Alert email sent: %s / %s / %s", event_type, target_name, rule_name)
    finally:
        smtp.quit()
