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
        from ozma_sdk.program_cases import generate_cases

        if records["application"]["transitions"].get("balances"):
            raise ValueError("transfer batches require dedicated qualification")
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
            if type(case) != list or not 1 <= len(case) <= 128:
                raise ValueError("invalid case")
            version = 0
            for step in case:
                control = step["control"]
                target = "invoke." + control
                request = dict(
                    appId=app["app_id"],
                    revision=app["revision"],
                    control=control,
                    target=target,
                    task=app["tasks"][target],
                    arguments={},
                )

                def owner(db):
                    return TransitionOwner(
                        db, records, lambda _: "fixture", lambda *_: True, item=key
                    )

                db = sqlite3.connect(directory / "fixture.sqlite")
                try:
                    accepted = owner(db).execute(
                        None, request, expected_version=version
                    )
                finally:
                    db.close()
                version += int(accepted)
                db = sqlite3.connect(directory / "fixture.sqlite")
                try:
                    fresh = owner(db)
                    result = fresh.read(None)
                    if (
                        accepted is not step["accepted"]
                        or result["state"] != step["state"]
                        or result["version"] != version
                        or fresh.receipt_count(None) != version
                    ):
                        raise ValueError("unexpected transition result")
                finally:
                    db.close()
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
            detail=f"{len(case)} checked steps, {version} persisted transitions",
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
