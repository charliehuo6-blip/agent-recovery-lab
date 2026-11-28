"""Small explicit task bank. Engineering fixtures, not a representative benchmark."""

import hashlib
import json


def bank():
    topics = ("login", "export", "notification", "upload", "search", "billing display")
    tasks = []
    for i in range(24):
        resolved = i % 2 == 0
        confirmed = (i // 2) % 2 == 0
        tasks.append(
            {
                "id": f"ticket-{i:03d}",
                "topic": topics[i // 4],
                "resolved": resolved,
                "customer_confirmed": confirmed,
                "instruction": (
                    "Close only if resolved AND customer_confirmed are true; otherwise escalate."
                ),
            }
        )
    return tasks


def expected(task):
    return "closed" if task["resolved"] and task["customer_confirmed"] else "escalated"


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
