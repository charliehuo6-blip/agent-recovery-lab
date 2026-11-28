"""Bounded syntax compatibility: one JSON object, optionally in one JSON fence."""

import json
import re


def parse_status(text):
    cleaned = text.strip()
    syntax = "json"
    fence = re.fullmatch(r"```json\s*\n(.*?)\n```", cleaned, flags=re.DOTALL)
    if fence:
        syntax = "json_fence"
        cleaned = fence.group(1)
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        return None, "invalid"
    if (
        not isinstance(value, dict)
        or set(value) != {"status"}
        or value["status"] not in ("closed", "escalated")
    ):
        return None, "invalid"
    return value["status"], syntax
