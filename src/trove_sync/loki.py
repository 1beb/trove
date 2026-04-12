"""Log push to Grafana Loki for trove-sync events."""

from __future__ import annotations

import json
import time
from typing import Any

import requests


def push_log(
    loki_url: str,
    labels: dict[str, str],
    message: str,
    timestamp: int | None = None,
) -> None:
    """Push a single log entry to Loki.

    Args:
        loki_url: Base Loki URL (e.g. "http://localhost:3100").
        labels: Stream labels dict (e.g. {"job": "trove-sync", "machine": "primary"}).
        message: The log line content.
        timestamp: Unix timestamp in nanoseconds. Defaults to current time.
    """
    if timestamp is None:
        timestamp = int(time.time() * 1_000_000_000)

    payload = {
        "streams": [
            {
                "stream": labels,
                "values": [[str(timestamp), message]],
            }
        ]
    }

    url = f"{loki_url.rstrip('/')}/loki/api/v1/push"

    try:
        resp = requests.post(url, json=payload, timeout=10)
        resp.raise_for_status()
    except requests.ConnectionError:
        print(f"Warning: could not connect to Loki at {loki_url}")
    except requests.Timeout:
        print(f"Warning: request to Loki at {loki_url} timed out")
    except requests.HTTPError as exc:
        print(f"Warning: Loki push failed with status {exc.response.status_code}: {exc}")
    except requests.RequestException as exc:
        print(f"Warning: Loki push failed: {exc}")


def log_sync_event(
    loki_url: str,
    machine: str,
    event_type: str,
    details: dict[str, Any],
) -> None:
    """Push a structured sync event to Loki.

    Args:
        loki_url: Base Loki URL.
        machine: Machine name originating the event.
        event_type: One of "sync_start", "sync_complete", "sync_error", "ingest_complete".
        details: Arbitrary dict of event details, serialized as JSON in the log line.
    """
    labels = {
        "job": "trove-sync",
        "machine": machine,
        "event_type": event_type,
    }

    message = json.dumps({"event_type": event_type, "machine": machine, **details})

    push_log(loki_url, labels, message)
