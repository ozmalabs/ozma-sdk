# SPDX-License-Identifier: MIT
"""Restricted bridge to a locally configured Ozagia console."""

import http.client
import json
import re

ROUTES = {
    "status": ("GET", "/api/status", set()),
    "projects": ("GET", "/api/projects", set()),
    "runs": ("GET", "/api/runs", set()),
    "requests": ("GET", "/api/runs/requests", set()),
    "run": ("GET", "/api/runs/session", {"id"}),
    "preview": ("POST", "/api/runs/preview", {"request", "idempotency_key"}),
    "lookup": ("POST", "/api/runs/lookup", {"request", "idempotency_key"}),
    "submit": ("POST", "/api/runs/submit", {"request", "idempotency_key"}),
    "cancel": ("POST", "/api/runs/cancel", {"session"}),
}


def invoke(binding, operation, args):
    if operation not in ROUTES or not isinstance(args, dict):
        raise ValueError
    method, path, required = ROUTES[operation]
    if set(args) != required:
        raise ValueError
    if operation == "run":
        if not isinstance(args["id"], str) or not re.fullmatch(
            r"[0-9a-f]{32}", args["id"]
        ):
            raise ValueError
        path += "?id=" + args["id"]
    if operation in ("preview", "submit", "lookup"):
        request, key = args["request"], args["idempotency_key"]
        if not isinstance(request, str) or not 1 <= len(request) <= 8000:
            raise ValueError
        if not isinstance(key, str) or not 1 <= len(key) <= 128:
            raise ValueError
    if operation == "cancel" and (
        not isinstance(args["session"], str)
        or not re.fullmatch(r"[0-9a-f]{32}", args["session"])
    ):
        raise ValueError
    if operation in ("submit", "cancel") and not binding["execute"]:
        raise PermissionError
    data = (
        json.dumps(args, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if method == "POST"
        else None
    )
    if data and len(data) > 16384:
        raise ValueError
    conn = http.client.HTTPConnection(
        "127.0.0.1", binding["port"], timeout=20 if operation == "status" else 8
    )
    try:
        conn.request(
            method,
            path,
            body=data,
            headers={
                "Cookie": "ozagia_console=" + binding["token"],
                "Origin": f"http://127.0.0.1:{binding['port']}",
                "Content-Type": "application/json",
            },
        )
        response = conn.getresponse()
        raw = response.read(1048577)
        if len(raw) > 1048576:
            raise OSError
        if response.status >= 400:
            return {
                "status": response.status,
                "body": {"error": "upstream request failed"},
            }
        if (
            response.status not in (200, 201)
            or "json" not in response.getheader("Content-Type", "").lower()
        ):
            raise OSError
        value = json.loads(raw)
        if binding["token"] in json.dumps(value, ensure_ascii=False):
            raise OSError
        if operation == "status":
            if not isinstance(value, dict):
                raise OSError
            errors = value.get("errors", [])
            if not isinstance(errors, list):
                raise OSError
            value = {
                "ok": value.get("ok"),
                "degraded": value.get("degraded"),
                "checked_at": value.get("checked_at"),
                "errors": len(errors),
            }
        if operation == "runs" and isinstance(value, dict):
            value["execute_enabled"] = bool(binding["execute"])
        return {"status": response.status, "body": value}
    finally:
        conn.close()
