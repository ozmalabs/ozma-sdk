# SPDX-License-Identifier: MIT
"""Bounded maintenance service-request bridge to Ozagia Console."""

import re
import time

from .delivery_ozagia import invoke

_DESCRIPTOR = "org.ozma.maintenance-operation/1"
_RECEIPT = "org.ozma.maintenance-receipt/1"
_PROVIDER = "ozagia-console"


class OzagiaConsole:
    def __init__(self, binding):
        self.binding = binding

    def capabilities(self):
        return {
            "schema": "org.ozma.maintenance-provider/1",
            "provider": _PROVIDER,
            "operation": "record-service-request",
            "evidence": "accepted",
        }

    @staticmethod
    def _valid_descriptor(descriptor):
        return (
            isinstance(descriptor, dict)
            and set(descriptor)
            == {"schema", "operation", "id", "pin", "job", "provider", "evidence"}
            and descriptor["schema"] == _DESCRIPTOR
            and descriptor["operation"] == "record-service-request"
            and isinstance(descriptor["id"], str)
            and re.fullmatch(r"[0-9a-f]{64}", descriptor["id"]) is not None
            and isinstance(descriptor["pin"], str)
            and re.fullmatch(r"[0-9a-f]{64}", descriptor["pin"]) is not None
            and type(descriptor["job"]) is int
            and descriptor["job"] > 0
            and descriptor["provider"] == _PROVIDER
            and descriptor["evidence"] == "accepted"
        )

    @staticmethod
    def _receipt(value, ident):
        if (
            not isinstance(value, dict)
            or set(value)
            != {"schema", "id", "provider", "status", "reference", "acceptedAtMs"}
            or value["schema"] != _RECEIPT
            or value["id"] != ident
            or value["provider"] != _PROVIDER
            or value["status"] != "accepted"
            or not isinstance(value["reference"], str)
            or not 1 <= len(value["reference"]) <= 128
            or type(value["acceptedAtMs"]) is not int
            or value["acceptedAtMs"] < 0
        ):
            raise OSError("uncertain or malformed Ozagia receipt")
        return value

    def recover(self, descriptor):
        receipt = self.lookup(descriptor["id"])
        if receipt is not None:
            return receipt
        result = invoke(self.binding, "lookup", self._payload(descriptor))
        body = result.get("body")
        if (
            result.get("status") != 200
            or not isinstance(body, dict)
            or body.get("schema") != "ozagia.console.run_lookup.v1"
            or body.get("accepted") is not True
        ):
            return None
        return self._accepted(
            descriptor["id"], body.get("session"), body.get("acceptedAtMs")
        )

    def lookup(self, operation_id):
        if (
            not isinstance(operation_id, str)
            or re.fullmatch(r"[0-9a-f]{64}", operation_id) is None
        ):
            raise ValueError("invalid operation id")
        result = invoke(self.binding, "requests", {})
        if not isinstance(result, dict) or result.get("status") not in (200, 201):
            raise OSError("uncertain Ozagia request lookup")
        body = result.get("body")
        # The console API returns a list of requests carrying idempotency_key.
        if isinstance(body, dict):
            if body.get("schema") == "ozagia.console.run_requests.v1":
                rows = body.get("requests")
                if (
                    not isinstance(rows, list)
                    or body.get("truncated") is not False
                    or not isinstance(body.get("project"), dict)
                ):
                    raise OSError("incomplete console view")
                matches = []
                for item in rows:
                    if (
                        not isinstance(item, dict)
                        or not isinstance(item.get("text"), str)
                        or not isinstance(item.get("requester"), dict)
                    ):
                        raise OSError("malformed request")
                    if item["requester"].get("mine") is True and item["text"].endswith(
                        "operation " + operation_id + "."
                    ):
                        matches.append(item)
                if len(matches) > 1:
                    raise OSError("ambiguous request")
                return (
                    self._accepted(
                        operation_id, matches[0].get("id"), matches[0].get("created_at")
                    )
                    if matches
                    else None
                )
            if set(body) == {"requests"}:
                body = body["requests"]
            else:
                raise OSError("malformed Ozagia request lookup")
        if not isinstance(body, list):
            raise OSError("malformed Ozagia request lookup")
        matches = [
            item
            for item in body
            if isinstance(item, dict) and item.get("idempotency_key") == operation_id
        ]
        if len(matches) > 1:
            raise OSError("ambiguous Ozagia request lookup")
        if not matches:
            # Any malformed row makes absence uncertain.
            if any(
                not isinstance(item, dict)
                or not isinstance(item.get("idempotency_key"), str)
                for item in body
            ):
                raise OSError("uncertain Ozagia request lookup")
            return None
        row = matches[0]
        receipt = row.get("receipt", row)
        return self._receipt(receipt, operation_id)

    def _accepted(self, ident, reference, stamp):
        if type(stamp) is not int or stamp <= 0:
            raise OSError("invalid timestamp")
        return self._receipt(
            dict(
                schema=_RECEIPT,
                id=ident,
                provider=_PROVIDER,
                status="accepted",
                reference=reference,
                acceptedAtMs=stamp,
            ),
            ident,
        )

    def submit(self, descriptor):
        if not self._valid_descriptor(descriptor):
            raise ValueError("invalid maintenance operation descriptor")
        if self.binding.get("execute") is not True:
            raise PermissionError("explicit execute=True required")
        return self._submit_payload(descriptor)

    def _payload(self, descriptor):
        request = (
            "Please review this service request and record it for human review. "
            "Do not perform, recommend, or initiate any repair. "
            f"Maintenance job {descriptor['job']}; operation {descriptor['id']}."
        )
        return {"request": request, "idempotency_key": descriptor["id"]}

    def _submit_payload(self, descriptor):
        payload = self._payload(descriptor)
        request = payload["request"]
        result = invoke(self.binding, "submit", payload)
        if not isinstance(result, dict) or result.get("status") not in (200, 201):
            raise OSError("uncertain Ozagia submission")
        body = result.get("body")
        if (
            isinstance(body, dict)
            and body.get("schema") == "ozagia.console.run_submit.v1"
            and body.get("state") == "running"
        ):
            return self._accepted(
                descriptor["id"], body.get("session"), time.time_ns() // 1_000_000
            )
        if (
            isinstance(body, dict)
            and body.get("schema") == "ozagia.console.run_request_created.v1"
        ):
            item = body.get("request")
            if not isinstance(item, dict) or item.get("text") != request:
                raise OSError("unexpected approval request")
            return self._accepted(
                descriptor["id"], item.get("id"), item.get("created_at")
            )
        return self._receipt(body, descriptor["id"])
