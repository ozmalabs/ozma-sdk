"""Bounded client for a pinned service-request ledger. No redirects or proxies."""

import hashlib
import http.client
import json
import os
import re
import stat
from urllib.parse import urlsplit


class RemoteLedger:
    def __init__(self, config_path, pin, capacity):
        fd = os.open(config_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or info.st_uid != os.geteuid()
                or info.st_mode & 0o077
                or info.st_size > 4096
            ):
                raise PermissionError("private provider configuration required")
            config = json.loads(f.read(4097))
        if (
            not isinstance(config, dict)
            or set(config) - {"caPem"} != {"pin", "origin", "secret"}
            or not all(isinstance(v, str) for v in config.values())
            or config["pin"] != pin
            or not re.fullmatch("[0-9a-f]{64}", pin)
            or not re.fullmatch("[A-Za-z0-9_-]{43}", config["secret"])
        ):
            raise ValueError("invalid provider configuration")
        origin = config["origin"]
        uri = urlsplit(origin)
        if (
            not uri.hostname
            or "@" in uri.netloc
            or origin != f"{uri.scheme}://{uri.netloc}"
            or not re.fullmatch(r"[A-Za-z0-9.\[\]:-]+", uri.netloc)
            or not (
                uri.scheme == "https"
                or uri.scheme == "http"
                and uri.hostname == "127.0.0.1"
                and uri.port
            )
        ):
            raise ValueError("expected HTTPS origin or loopback")
        self.uri = uri
        self.tls = {}
        if "caPem" in config:
            import ssl

            if uri.scheme != "https":
                raise ValueError("CA requires HTTPS")
            self.tls["context"] = ssl.create_default_context(cadata=config["caPem"])
        self.origin = origin
        self._secret = config["secret"]
        self.pin = pin
        self.capacity = capacity
        self.remaining = None

    def _post(self, command, data):
        raw = json.dumps(data, separators=(",", ":")).encode()
        if len(raw) > 1024:
            raise ValueError("provider request too large")
        cls = (
            http.client.HTTPSConnection
            if self.uri.scheme == "https"
            else http.client.HTTPConnection
        )
        conn = cls(self.uri.hostname, self.uri.port, timeout=5, **self.tls)
        try:
            conn.request(
                "POST",
                "/provider/" + command,
                raw,
                {
                    "Content-Type": "application/json",
                    "X-Ozma-Action": "1",
                    "Authorization": "Bearer " + self._secret,
                },
            )
            response = conn.getresponse()
            if response.status == 204 and command == "lookup":
                return None
            if response.status == 507 and command == "submit":
                raise OverflowError("provider full")
            if response.status == 403:
                raise PermissionError("provider denied")
            if (
                response.status != 200
                or response.headers.get_content_type() != "application/json"
            ):
                raise OSError("unexpected provider reply")
            body = response.read(4097)
            if len(body) > 4096:
                raise OSError("provider reply too large")
            result = json.loads(body)
            if not isinstance(result, dict):
                raise OSError("invalid provider reply")
            return result
        except http.client.HTTPException as exc:
            raise OSError("provider connection interrupted") from exc
        finally:
            conn.close()

    def capabilities(self):
        result = self._post("capabilities", {})
        installation = result.pop("installation", None)
        if not isinstance(installation, str) or not re.fullmatch(
            "[0-9a-f]{64}", installation
        ):
            raise ValueError("invalid ledger identity")
        self.installation = installation
        expected = dict(
            schema="org.ozma.maintenance-provider/1",
            provider="remote-ledger",
            operation="record-service-request",
            evidence="accepted",
        )
        remaining = result.get("remaining")
        if (
            type(remaining) is not int
            or not 0 <= remaining <= self.capacity
            or type(result.get("capacity")) is not int
            or result
            != dict(expected, pin=self.pin, capacity=self.capacity, remaining=remaining)
        ):
            raise ValueError("provider scope or capacity mismatch")
        self.remaining = remaining
        return expected

    def _operation(self, command, descriptor):
        if (
            descriptor.get("pin") != self.pin
            or descriptor.get("provider") != "remote-ledger"
        ):
            raise ValueError("wrong provider scope")
        receipt = self._post(command, descriptor)
        if receipt is None:
            return None
        from .maintenance_dispatch import _valid

        reference = hashlib.sha256(
            json.dumps(descriptor, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        if (
            not (_valid(receipt, descriptor) or cancelled(receipt, descriptor))
            or receipt["reference"] != reference
        ):
            raise OSError("invalid provider evidence")
        return receipt

    def lookup(self, operation_id, *, descriptor):
        if descriptor["id"] != operation_id:
            raise ValueError("wrong operation identity")
        return self._operation("lookup", descriptor)

    def submit(self, descriptor):
        return self._operation("submit", descriptor)

    def cancel(self, descriptor):
        return self._operation("cancel", descriptor)


def select(candidates, pin, capacity, minimum, prefer_loopback=False):
    """Choose only during provisioning. Never move an in-flight queue."""
    if not 1 <= len(candidates) <= 8 or not 1 <= minimum <= capacity <= 1024:
        raise ValueError("invalid provider budget")
    eligible = []
    for index, path in enumerate(candidates):
        try:
            client = RemoteLedger(path, pin, capacity)
            client.capabilities()
        except (OSError, ValueError):
            continue
        if client.remaining >= minimum:
            eligible.append(
                (
                    prefer_loopback and client.uri.hostname == "127.0.0.1",
                    client.remaining,
                    -index,
                )
            )
    if not eligible:
        raise ValueError("no compatible provider with sufficient capacity")
    return candidates[-max(eligible)[2]]


def cancelled(r, d):
    return (
        isinstance(r, dict)
        and len(r) == 6
        and r.get("schema") == "org.ozma.maintenance-cancellation/1"
        and r.get("status") == "cancelled"
        and r.get("provider") == d["provider"] == "remote-ledger"
        and r.get("id") == d["id"]
        and type(r.get("cancelledAtMs")) is int
        and 0 < r["cancelledAtMs"] < 2**63
        and r.get("reference")
        == hashlib.sha256(
            json.dumps(d, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    )


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser(
        description="Select one remote ledger before initial deployment"
    )
    p.add_argument("pin")
    p.add_argument("candidates", nargs="+")
    p.add_argument("--capacity", type=int, required=True)
    p.add_argument("--minimum", type=int, default=1)
    p.add_argument("--prefer-loopback", action="store_true")
    args = p.parse_args()
    print(
        select(
            args.candidates, args.pin, args.capacity, args.minimum, args.prefer_loopback
        )
    )
