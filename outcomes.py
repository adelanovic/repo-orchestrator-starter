"""Read small, trusted public endpoints without sending repository credentials."""
from datetime import datetime, timezone
import json
import math
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def validate(checks):
    if not isinstance(checks, dict):
        raise ValueError("outcomes must map names to checks")
    for name, check in checks.items():
        if not name or not isinstance(check, dict) or set(check) - {
                "url", "contains", "field", "minimum", "max_age_hours"}:
            raise ValueError("Invalid outcome check")
        url = urlsplit(check.get("url", ""))
        if url.scheme != "https" or not url.hostname or url.username is not None or url.fragment:
            raise ValueError("Provide a trusted HTTPS URL without credentials or fragments")
        for key in ("contains", "field"):
            if key in check and (not isinstance(check[key], str) or not check[key]):
                raise ValueError(f"Expected nonempty {key}")
        for key in ("minimum", "max_age_hours"):
            if key in check:
                n = check[key]
                if type(n) not in (float, int) or not math.isfinite(n) or not check.get("field"):
                    raise ValueError(f"{key} requires a number and a JSON field")
        if "max_age_hours" in check and ("minimum" in check or check["max_age_hours"] <= 0):
            raise ValueError("Use a separate timestamp check with a positive age limit")


def evaluate(check, body, now):
    def result(ok, detail):
        return {"state": "success" if ok else "failure", "detail": detail}

    if "contains" in check and check["contains"] not in body:
        return result(False, "Expected text missing")
    if "field" not in check:
        return result(True, "Expected text found" if "contains" in check else "HTTP 2xx")
    try:
        value = json.loads(body)
        for part in check["field"].split("."):
            value = value[part]
        if "max_age_hours" in check:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
            hours = (now - stamp).total_seconds() / 3600
            limit = check["max_age_hours"]
            return result(0 <= hours <= limit, f"Age {hours:.1f}h / limit {limit}h")
        if "minimum" in check:
            count = len(value) if isinstance(value, list) else value
            if type(count) not in (int, float) or not math.isfinite(count):
                return result(False, "Expected an array or number")
            return result(count >= check["minimum"], f"{count} / minimum {check['minimum']}")
        return result(value is not None, "Field present" if value is not None else "Null field")
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return result(False, "Invalid JSON, missing field or invalid timestamp")


def probe(check):
    try:
        with build_opener(NoRedirect).open(check["url"], timeout=10) as response:
            body = response.read(1048577)
            if len(body) > 1048576:
                return {"state": "failure", "detail": "Response exceeds 1 MiB"}
            return evaluate(check, body.decode("utf-8-sig"), datetime.now(timezone.utc))
    except (OSError, ValueError) as exc:
        return {"state": "failure", "detail": f"Endpoint unavailable ({getattr(exc, 'code', type(exc).__name__)})"}
