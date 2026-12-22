# SPDX-License-Identifier: MIT
"""Signed availability and bounded calibration for operator-approved deployment edges."""

import json
from copy import deepcopy
from statistics import median

from . import delta_events
from .inference_mesh import MAX, _check, _fields, _id, _n, materialize
from .inference_routing import _digest, _unique

KIND = "org.ozma.inference-availability/1"


def advertisement(
    ledger,
    *,
    mesh,
    system,
    sequence,
    observed_ms,
    expires_ms,
    offers,
    pools,
    signer,
    private_key,
):
    """Publish a complete snapshot for one pinned system, with no endpoints or secrets."""
    ref = dict(
        system=system,
        sequence=sequence,
        observed_ms=observed_ms,
        expires_ms=expires_ms,
        offers=offers,
        pools=pools,
    )
    _validate(ref)
    scope = "inference:" + _id(mesh)
    point = ledger.append(scope, KIND, ref)
    return delta_events.envelope(
        dict(scope=scope, kind=KIND, point=point, parents=[], ref=ref),
        signer=_id(signer),
        private_key=private_key,
    )


def _validate(ref):
    _fields(ref, ("system", "sequence", "observed_ms", "expires_ms", "offers", "pools"))
    _id(ref["system"])
    _n(ref["sequence"], MAX, 1)
    _check(_n(ref["observed_ms"], 10**15) < _n(ref["expires_ms"], 10**15))
    for field in ("offers", "pools"):
        _check(type(ref[field]) is dict and 0 < len(ref[field]) <= 512)
    for key, row in ref["offers"].items():
        _id(key)
        _fields(row, ("enabled", "tokens_s", "ttft_ms", "switch_ms"))
        _check(type(row["enabled"]) is bool)
        _n(row["tokens_s"], MAX, 1)
        _n(row["ttft_ms"])
        _n(row["switch_ms"])
    for key, row in ref["pools"].items():
        _id(key)
        _fields(row, ("busy", "queue_ms"))
        _n(row["busy"])
        _n(row["queue_ms"])


def _spec(graph):
    values = deepcopy(graph)
    revision = values.pop("revision")
    values.pop("schema")
    _check(materialize(**values) == graph and revision == graph["revision"])
    return values


def discover(owner, topology, peers, fetch, *, expected, max_age_ms=60000):
    """Pull signed event bytes from host-selected peers, never from a request URL.

    A missing peer disables its edges. Invalid signatures or rollback abort publication.
    Only telemetry can change. Pools cannot be advertised by multiple systems.
    """
    _n(max_age_ms, MAX, 1)
    data = _spec(topology)
    mesh = data["mesh"]
    _check(type(peers) is dict and 0 < len(peers) <= 256)
    seen = {}
    sources = {}
    covered = set()
    missing = []
    for system, (signer, key) in peers.items():
        _id(system)
        _id(signer)
        offers = {k: o for k, o in data["offers"].items() if o["system"] == system}
        pools = {o["pool"] for o in offers.values()}
        _check(offers and not covered.intersection(pools))
        _check(
            not any(
                o["pool"] in pools and o["system"] != system
                for o in data["offers"].values()
            )
        )
        covered.update(pools)
        try:
            raw = fetch(system)
        except OSError:
            raw = None
        if raw is None:
            missing.append(system)
            for o in offers.values():
                o["enabled"] = False
            continue
        _check(type(raw) is bytes and len(raw) <= 262144)
        event = json.loads(raw, object_pairs_hook=_unique)
        record = delta_events.verify_event(event, keys={signer: key})
        _check(record["scope"] == "inference:" + mesh and record["kind"] == KIND)
        ref = record["ref"]
        _validate(ref)
        _check(
            ref["system"] == system
            and set(ref["offers"]) == set(offers)
            and set(ref["pools"]) == pools
        )
        until = min(ref["expires_ms"], ref["observed_ms"] + max_age_ms)
        _check(ref["observed_ms"] <= owner.clock() < until)
        data["expires_ms"] = min(data["expires_ms"], until)
        for name, reading in ref["offers"].items():
            offers[name].update(
                reading, enabled=offers[name]["enabled"] and reading["enabled"]
            )
        for name, reading in ref["pools"].items():
            data["pools"][name].update(reading)
        seen[system] = (ref["sequence"], record["point"])
        sources[system] = record["point"]
    graph = materialize(**data)
    with owner._transaction() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS inference_peers(mesh TEXT,system TEXT,sequence INTEGER,
                   point TEXT,PRIMARY KEY(mesh,system))""")
        for system, (seq, point) in seen.items():
            prior = db.execute(
                "SELECT sequence,point FROM inference_peers WHERE mesh=? AND system=?",
                (mesh, system),
            ).fetchone()
            if prior and not (seq > prior[0] or (seq, point) == prior):
                raise ValueError("Stale or conflicting advertisement")
            db.execute(
                "INSERT OR REPLACE INTO inference_peers VALUES(?,?,?,?)",
                (mesh, system, seq, point),
            )
        owner._publish(db, graph, expected)
    return dict(revision=graph["revision"], sources=sources, missing=sorted(missing))


def _binding(offer):
    return _digest(
        {
            k: v
            for k, v in offer.items()
            if k not in {"enabled", "switch_ms", "ttft_ms", "tokens_s"}
        }
    )


def observe(owner, mesh, principal, request, *, verified, evidence, first_ms=None):
    """Trusted verifier feedback only. Idempotent per settled request."""
    _check(type(verified) is bool)
    _id(evidence)
    with owner._transaction() as db:
        row = db.execute(
            "SELECT body,receipt FROM inference_orders WHERE mesh=? AND principal=? AND request=?",
            (mesh, principal, request),
        ).fetchone()
        _check(row and row[1])
        body = json.loads(row[0])
        receipt = json.loads(row[1])
        if first_ms is not None:
            _n(first_ms, receipt["elapsed_ms"])
        sample = dict(
            verified=verified,
            evidence=evidence,
            first_ms=first_ms,
            receipt=receipt,
            binding=_binding(body["offer"]),
            task=body["demand"]["task"],
        )
        db.execute("""CREATE TABLE IF NOT EXISTS inference_samples(mesh TEXT,principal TEXT,request TEXT,
                   at_ms INTEGER,body TEXT,PRIMARY KEY(mesh,principal,request))""")
        prior = db.execute(
            "SELECT body FROM inference_samples WHERE mesh=? AND principal=? AND request=?",
            (mesh, principal, request),
        ).fetchone()
        if prior:
            _check(json.loads(prior[0]) == sample)
        else:
            db.execute(
                "INSERT INTO inference_samples VALUES(?,?,?,?,?)",
                (mesh, principal, request, owner.clock(), json.dumps(sample)),
            )


def calibrate(owner, baseline, *, since_ms, min_samples=10, scarcity=None):
    """Return a candidate graph only. Supply the original priors, not the last calibration."""
    data = _spec(baseline)
    _n(since_ms, 10**15)
    _n(min_samples, 10000, 2)
    with owner._transaction() as db:
        rows = []
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='inference_samples'"
        ).fetchone():
            rows = [
                json.loads(row[0])
                for row in db.execute(
                    "SELECT body FROM inference_samples WHERE mesh=? AND at_ms BETWEEN ? AND ? ORDER BY rowid DESC LIMIT 10000",
                    (data["mesh"], since_ms, owner.clock()),
                )
            ]
    by_task = {}
    by_offer = {}
    support = {}
    for row in rows:
        r = row["receipt"]
        key = r["offer"]
        o = data["offers"].get(key)
        if not o or row["binding"] != _binding(o):
            continue
        by_task.setdefault((o["model"], row["task"]), []).append(row["verified"])
        if (
            row["first_ms"] is not None
            and r["elapsed_ms"] > row["first_ms"]
            and r["output"] > 1
        ):
            by_offer.setdefault(key, []).append(
                (
                    row["first_ms"],
                    1000 * (r["output"] - 1) // (r["elapsed_ms"] - row["first_ms"]),
                )
            )
    for (model, task), values in by_task.items():
        scores = data["models"][model]["quality"]
        n = len(values)
        support.setdefault(model, {})[task] = n
        if n >= min_samples and task in scores:
            scores[task] = (scores[task] * min_samples + 10000 * sum(values)) // (
                min_samples + n
            )
    for key, values in by_offer.items():
        if len(values) >= min_samples:
            data["offers"][key].update(
                ttft_ms=int(median(v[0] for v in values)),
                tokens_s=max(1, int(median(v[1] for v in values))),
            )
    for key, forecast in (scarcity or {}).items():
        _fields(
            forecast, ("waiting_value", "available_seconds", "remaining", "allowance")
        )
        value = _n(forecast["waiting_value"])
        seconds = _n(forecast["available_seconds"], MAX, 1)
        allowance = _n(forecast["allowance"], MAX, 1)
        remaining = _n(forecast["remaining"], allowance)
        pool = data["pools"][key]
        pool["shadow_per_s"] = min(
            MAX,
            pool["shadow_per_s"]
            + value * (2 * allowance - remaining) // (seconds * allowance),
        )
    return dict(
        graph=materialize(**data),
        support=support,
        timing_samples={k: len(v) for k, v in by_offer.items()},
    )
