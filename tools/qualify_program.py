"""Run a generated finite-state program's declared cases in a private Ozagia journal."""

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path

from ozagia.core.outcomes import OutcomeStore
from ozma_sdk.program_transition import TransitionOwner
from ozma_sdk.widget_intent import validate_records


def qualify(records, cases, directory):
    records = validate_records(records)
    if cases is None:
        from ozma_sdk.program_cases import generate_cases, generate_transfer_cases

        if records["application"]["transitions"].get("balances"):
            cases = generate_transfer_cases(records)
        else:
            cases = generate_cases(records)
    app = records["application"]
    if type(cases) != list or not 1 <= len(cases) <= 64:
        raise ValueError("expected 1–64 cases")
    directory.mkdir(mode=0o700)
    store = OutcomeStore(directory)
    intent = "qualification"
    store.submit_intent(
        "Generated program transition conformance",
        intent_id=intent,
        context_refs=[app["revision"]],
    )
    for i in range(len(cases)):
        store.add_work(intent, "Check transition scenario", work_id=f"case-{i}")
    for i, case in enumerate(cases):
        key = f"case-{i}"
        store.start_attempt(
            intent,
            key,
            attempt_id=key,
            worker_ref="local-sqlite",
            baseline_ref=app["revision"],
        )
        try:
            from contextlib import closing

            spec = app["transitions"]
            limit = spec.get("history_limit", 4096)

            def owner(db, item=key):
                return TransitionOwner(
                    db, records, lambda _: "fixture", lambda *_: True, item=item
                )

            def request_for(control):
                target = "invoke." + control
                return dict(
                    appId=app["app_id"],
                    revision=app["revision"],
                    control=control,
                    target=target,
                    task=app["tasks"][target],
                    arguments={},
                )

            def connect():
                return closing(sqlite3.connect(directory / "fixture.sqlite"))

            version = 0
            if type(case) == dict and "transfer" in case:
                controls = case["transfer"]
                reason = case["reason"]
                prefix = case.get("prefix", 0)
                if (
                    type(prefix) != int
                    or not 0 <= prefix < 128
                    or len(controls) != 2
                    or reason not in ("stale", "unbalanced", "bounds")
                ):
                    raise ValueError("invalid transfer case")
                count = prefix + 1
                items = [key + "-a", key + "-b"]
                for n in range(count):
                    steps = [
                        (item, request_for(k), n + int(i == 1 and reason == "stale"))
                        for i, (item, k) in enumerate(zip(items, controls))
                    ]
                    with connect() as db:
                        try:
                            accepted = owner(db).execute_many(None, steps)
                        except ValueError as exc:
                            if (
                                reason != "unbalanced"
                                or str(exc) != "unbalanced transfer"
                            ):
                                raise
                            accepted = False
                        else:
                            if reason == "unbalanced":
                                raise ValueError("missing conservation rejection")
                    if accepted is not (n < prefix):
                        raise ValueError("unexpected batch result")
                    version += int(accepted)
                    with connect() as db:
                        for item, k in zip(items, controls):
                            fresh = owner(db, item)
                            result = fresh.read(None)
                            delta = spec["transitions"][k]["adjust"]
                            expected = {
                                name: limits["initial"] + version * delta.get(name, 0)
                                for name, limits in spec["balances"].items()
                            }
                            if (
                                result["state"] != spec["initial"]
                                or result["version"] != version
                                or result["balances"] != expected
                                or fresh.receipt_count(None) != min(limit, version)
                            ):
                                raise ValueError("unexpected transfer result")
            else:
                if type(case) != list or not 1 <= len(case) <= 128:
                    raise ValueError("invalid case")
                count = len(case)
                for step in case:
                    with connect() as db:
                        accepted = owner(db).execute(
                            None, request_for(step["control"]), expected_version=version
                        )
                    version += int(accepted)
                    with connect() as db:
                        fresh = owner(db)
                        result = fresh.read(None)
                        if (
                            accepted is not step["accepted"]
                            or result["state"] != step["state"]
                            or result["version"] != version
                            or fresh.receipt_count(None) != min(limit, version)
                        ):
                            raise ValueError("unexpected transition result")
        except Exception:
            store.finish_attempt(intent, key, "failed")
            raise
        store.record_evidence(
            intent,
            source=key,
            method="isolated SQLite replay",
            evidence_id=key,
            artifact_digest=hashlib.sha256(
                json.dumps(case, sort_keys=True).encode()
            ).hexdigest(),
            detail=f"{count} checked steps, {version} persisted transitions",
        )
        store.finish_attempt(
            intent,
            key,
            "succeeded",
            evidence_refs=[store.inspect(intent)["evidence"][-1]["record_id"]],
            require_current_evidence=True,
        )
    store.record_outcome(
        intent,
        evidence_refs=list(store.materialize().evidence),
        summary=f"{len(cases)} generated scenarios passed",
    )
    return store.delta_head(intent)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("journal", type=Path)
    args = parser.parse_args()
    if args.fixture.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("oversized fixture")
    data = json.loads(args.fixture.read_bytes())
    print(qualify(data["records"], data.get("cases"), args.journal))
