"""Bounded finite-state Application IR and a transactional reference owner."""

import hashlib
import json
import re
from copy import deepcopy

from .program_intent import plan
from .widget_intent import identifier, validate_records

SCHEMA = "org.ozma.program-transitions/1"


def compile_transitions(intent, spec):
    if (
        type(spec) != dict
        or set(spec) - {"balances", "migrations", "history_limit"}
        != {"schema", "domains", "initial", "transitions", "forbidden"}
        or spec["schema"] != SCHEMA
        or len(json.dumps(spec)) > 65536
    ):
        raise ValueError("invalid transition profile")
    domains = spec["domains"]
    if type(domains) != dict or not 1 <= len(domains) <= 64:
        raise ValueError("invalid state domains")
    for key, values in domains.items():
        identifier(key)
        if (
            type(values) != list
            or not 1 <= len(values) <= 64
            or len({identifier(v) for v in values}) != len(values)
        ):
            raise ValueError("invalid state values")

    def pattern(fields):
        if (
            type(fields) != dict
            or not fields
            or any(k not in domains or v not in domains[k] for k, v in fields.items())
        ):
            raise ValueError("invalid state pattern")

    pattern(spec["initial"])
    if domains.keys() != spec["initial"].keys():
        raise ValueError("incomplete initial state")
    if type(spec["forbidden"]) != list or len(spec["forbidden"]) > 128:
        raise ValueError("invalid invariants")
    for invalid in spec["forbidden"]:
        pattern(invalid)
    if not valid(spec, spec["initial"]):
        raise ValueError("invalid initial state")
    limit = spec.get("history_limit", 64)
    if type(limit) != int or not 1 <= limit <= 4096:
        raise ValueError("invalid history limit")
    migrations = spec.get("migrations", {})
    if type(migrations) != dict or len(migrations) > 16:
        raise ValueError("invalid migrations")
    for revision, fields in migrations.items():
        if (
            type(revision) != str
            or not re.fullmatch("[a-f0-9]{64}", revision)
            or type(fields) != dict
            or fields.keys() != domains.keys()
        ):
            raise ValueError("invalid migration source or destination")
        for name, rule in fields.items():
            if type(rule) != dict:
                raise ValueError("invalid migration rule")
            if set(rule) == {"constant"}:
                if rule["constant"] not in domains[name]:
                    raise ValueError("invalid migration constant")
            elif set(rule) == {"from", "values"}:
                identifier(rule["from"])
                values = rule["values"]
                if type(values) != dict or not 1 <= len(values) <= 64:
                    raise ValueError("invalid migration values")
                for before, after in values.items():
                    identifier(before)
                    if after not in domains[name]:
                        raise ValueError("invalid migration value")
            else:
                raise ValueError("invalid migration rule")
    commands = {c["id"] for c in intent["controls"] if c["activation"] == "discrete"}
    actions = spec["transitions"]
    if type(actions) != dict or not actions or actions.keys() - commands:
        raise ValueError("unknown transition")
    balances = spec.get("balances", {})
    if type(balances) != dict or len(balances) > 32:
        raise ValueError("invalid balances")
    for name, limits in balances.items():
        identifier(name)
        if (
            type(limits) != dict
            or set(limits) != {"initial", "min", "max"}
            or any(type(n) != int or abs(n) > 2**53 - 1 for n in limits.values())
            or not limits["min"] <= limits["initial"] <= limits["max"]
        ):
            raise ValueError("invalid balance bounds")
    for key, action in actions.items():
        if type(action) != dict or set(action) - {"adjust"} != {
            "when",
            "set",
            "invalidate",
        }:
            raise ValueError("invalid transition")
        delta = action.get("adjust", {})
        if (
            type(delta) != dict
            or delta.keys() - balances.keys()
            or any(
                type(n) != int or not 0 < abs(n) <= 2**53 - 1 for n in delta.values()
            )
        ):
            raise ValueError("invalid adjustment")
        pattern(action["when"])
        pattern(action["set"])
        reset = action["invalidate"]
        if (
            type(reset) != list
            or any(type(k) != str or k not in actions or k == key for k in reset)
            or len(set(reset)) != len(reset)
        ):
            raise ValueError("invalid invalidation")
    if len(actions) > 128:
        raise ValueError("too many transitions")
    return deepcopy(spec)


def matches(state, condition):
    return all(state[k] == v for k, v in condition.items())


def valid(spec, state):
    return not any(matches(state, pattern) for pattern in spec["forbidden"])


class TransitionOwner:
    """One private versioned aggregate per principal, program revision and item.

    Confirmation is a trusted host interaction before execute. Authorization
    and state guards are evaluated again inside the owner transaction.
    """

    def __init__(
        self,
        db,
        records,
        principal_for_session,
        authorize,
        *,
        item="default",
        authorize_item=None,
    ):
        self.db = db
        self.records = validate_records(records)
        self.app = self.records["application"]
        self.spec = self.app["transitions"]
        self.item = identifier(item)
        self.identity = principal_for_session
        self.authorize = authorize
        self.authorize_item = authorize_item
        db.execute(
            "CREATE TABLE IF NOT EXISTS program_requests(scope TEXT,request_id TEXT,digest TEXT,PRIMARY KEY(scope,request_id)) WITHOUT ROWID"
        )
        if self.spec.get("balances"):
            db.execute(
                "CREATE TABLE IF NOT EXISTS program_balances(scope TEXT PRIMARY KEY,body TEXT) WITHOUT ROWID"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS program_balance_history(scope TEXT,version INTEGER,body TEXT,PRIMARY KEY(scope,version)) WITHOUT ROWID"
            )
        if "history_limit" in self.spec:
            db.execute(
                "CREATE TABLE IF NOT EXISTS program_checkpoints(scope TEXT PRIMARY KEY,version INTEGER,body TEXT) WITHOUT ROWID"
            )
        db.execute(
            "CREATE TABLE IF NOT EXISTS program_migrations(origin TEXT PRIMARY KEY,destination TEXT UNIQUE,source_version INTEGER) WITHOUT ROWID"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS program_states(scope TEXT PRIMARY KEY,version INTEGER,state TEXT,completed TEXT) WITHOUT ROWID"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS program_receipts(scope TEXT,version INTEGER,actor TEXT,command TEXT,before_state TEXT,after_state TEXT,PRIMARY KEY(scope,version)) WITHOUT ROWID"
        )
        self.dependents = {key: set() for key in self.spec["transitions"]}
        for resource in self.app.get("resources", {}).values():
            self.dependents.setdefault(resource["producer"], set()).update(
                resource["consumers"]
            )
        for key, rule in self.records["intent"]["extensions"][
            "org.ozma.program-commands/1"
        ]["rules"].items():
            for parent in rule.get("requires", []):
                self.dependents.setdefault(parent, set()).add(key)

    def _scope(self, session, operation, item=None):
        item = self.item if item is None else item
        actor = self.identity(session)
        if (
            type(actor) != str
            or not actor.strip()
            or len(actor) > 256
            or self.authorize(actor, operation) is not True
            or (
                self.authorize_item is not None
                and self.authorize_item(actor, item, operation) is not True
            )
        ):
            raise PermissionError("denied")
        return actor, json.dumps(
            [actor, self.app["app_id"], self.app["revision"], item]
        )

    def _load(self, scope):
        row = self.db.execute(
            "SELECT version,state,completed FROM program_states WHERE scope=?", (scope,)
        ).fetchone()
        if row is None:
            return 0, deepcopy(self.spec["initial"]), set()
        return row[0], json.loads(row[1]), set(json.loads(row[2]))

    def _balances(self, scope):
        if not self.spec.get("balances"):
            return {}
        row = self.db.execute(
            "SELECT body FROM program_balances WHERE scope=?", (scope,)
        ).fetchone()
        return (
            json.loads(row[0])
            if row
            else {k: v["initial"] for k, v in self.spec.get("balances", {}).items()}
        )

    def _adjust(self, balances, action):
        result = dict(balances)
        for key, delta in action.get("adjust", {}).items():
            limits = self.spec["balances"][key]
            result[key] += delta
            if not limits["min"] <= result[key] <= limits["max"]:
                return None
        return result

    def _facts(self, state, completed, balances):
        return {"completed." + k: True for k in completed} | {
            "eligible." + k: matches(state, t["when"])
            and valid(self.spec, state | t["set"])
            and self._adjust(balances, t) is not None
            for k, t in self.spec["transitions"].items()
        }

    def read(self, session):
        _, scope = self._scope(session, "read")
        self.db.execute("SAVEPOINT program_snapshot")
        try:
            version, state, completed = self._load(scope)
            balances = self._balances(scope)
            result = dict(
                version=version,
                state=state,
                facts=self._facts(state, completed, balances),
            )
            if balances:
                result["balances"] = balances
            return result
        finally:
            self.db.execute("RELEASE program_snapshot")

    def checkpoint(self, session):
        _, scope = self._scope(session, "read")
        if "history_limit" not in self.spec:
            return None
        row = self.db.execute(
            "SELECT body FROM program_checkpoints WHERE scope=?", (scope,)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def history(self, session, *, after=0):
        _, scope = self._scope(session, "read")
        if type(after) != int or after < 0:
            raise ValueError("invalid cursor")
        return self._history(scope, after)

    def _history(self, scope, after):
        query = "SELECT version,command,after_state,NULL FROM program_receipts"
        if self.spec.get("balances"):
            query = "SELECT version,command,after_state,body FROM program_receipts LEFT JOIN program_balance_history USING(scope,version)"
        return [
            dict(
                version=v,
                command=k,
                state=json.loads(body),
                balances=json.loads(amounts or "{}"),
            )
            for v, k, body, amounts in self.db.execute(
                query + " WHERE scope=? AND version>? ORDER BY version LIMIT 64",
                (scope, after),
            )
        ]

    def receipt_count(self, session):
        _, scope = self._scope(session, "read")
        return self.db.execute(
            "SELECT count(*) FROM program_receipts WHERE scope=?", (scope,)
        ).fetchone()[0]

    def execute(self, session, request, *, expected_version, request_id=None):
        return self.execute_many(
            session, [(self.item, request, expected_version)], request_id=request_id
        )

    def _validate_request(self, request, expected_version):
        if (
            type(expected_version) != int
            or expected_version < 0
            or type(request) != dict
        ):
            raise ValueError("invalid request")
        key = identifier(request.get("control"))
        target = "invoke." + key
        if key not in self.spec["transitions"]:
            raise ValueError("unknown transition")
        task = self.app["tasks"][target]
        expected = dict(
            appId=self.app["app_id"],
            revision=self.app["revision"],
            control=key,
            target=target,
            task=task,
            arguments={},
        )
        if json.dumps(request, sort_keys=True) != json.dumps(expected, sort_keys=True):
            raise ValueError("unadmitted request")
        return key, task

    def execute_many(self, session, steps, *, request_id=None):
        """Atomic distinct-item commands. All integer balance deltas must net to zero."""
        if type(steps) != list or not 1 <= len(steps) <= 32:
            raise ValueError("invalid batch")
        validated = []
        seen = set()
        net = {}
        for item, request, version in steps:
            identifier(item)
            if item in seen:
                raise ValueError("duplicate item")
            seen.add(item)
            key, task = self._validate_request(request, version)
            validated.append((item, key, task, version))
            for name, delta in self.spec["transitions"][key].get("adjust", {}).items():
                net[name] = net.get(name, 0) + delta
        if any(net.values()):
            raise ValueError("unbalanced transfer")
        if request_id is not None:
            if type(request_id) != str or not 1 <= len(request_id) <= 128:
                raise ValueError("invalid request id")
            digest = hashlib.sha256(
                json.dumps(validated, sort_keys=True).encode()
            ).hexdigest()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            actors = [
                self._scope(session, t["operation"], item)[0]
                for item, _, t, _ in validated
            ]
            if len(set(actors)) != 1:
                raise PermissionError("session changed")
            actor = actors[0]
            base = [actor, self.app["app_id"], self.app["revision"]]
            namespace = json.dumps(base)
            if request_id is not None:
                prior = self.db.execute(
                    "SELECT digest FROM program_requests WHERE scope=? AND request_id=?",
                    (namespace, request_id),
                ).fetchone()
                if prior:
                    if prior[0] != digest:
                        raise ValueError("request id reused")
                    self.db.rollback()
                    return True
            for item, key, task, expected_version in validated:
                scope = json.dumps(base + [item])
                if self.db.execute(
                    "SELECT 1 FROM program_migrations WHERE origin=?", (scope,)
                ).fetchone() or not self._apply(actor, scope, key, expected_version):
                    self.db.rollback()
                    return False
            if request_id is not None:
                self.db.execute(
                    "INSERT INTO program_requests VALUES(?,?,?)",
                    (namespace, request_id, digest),
                )
            self.db.commit()
            return True
        except BaseException:
            self.db.rollback()
            raise

    def _apply(self, actor, scope, key, expected_version):
        version, state, completed = self._load(scope)
        balances = self._balances(scope)
        groups = plan(self.records, state=self._facts(state, completed, balances))
        if version != expected_version or not any(
            i["enabled"] and i["id"] == key for g in groups for i in g["items"]
        ):
            return False
        action = self.spec["transitions"][key]
        result = state | action["set"]
        if not matches(state, action["when"]) or not valid(self.spec, result):
            raise ValueError("invariant violation")
        pending = set(action["invalidate"]) | self.dependents.get(key, set())
        invalid = set()
        while pending:
            k = pending.pop()
            invalid.add(k)
            pending.update(self.dependents.get(k, set()) - invalid)
        completed.difference_update(invalid)
        completed.add(key)
        body = json.dumps(result, sort_keys=True)
        self.db.execute(
            "INSERT OR REPLACE INTO program_states VALUES(?,?,?,?)",
            (scope, version + 1, body, json.dumps(sorted(completed))),
        )
        self.db.execute(
            "INSERT INTO program_receipts VALUES(?,?,?,?,?,?)",
            (
                scope,
                version + 1,
                actor,
                key,
                json.dumps(state, sort_keys=True),
                body,
            ),
        )
        if balances:
            self._write_balances(scope, version + 1, self._adjust(balances, action))
        if "history_limit" in self.spec and version >= self.spec["history_limit"]:
            cutoff = version + 1 - self.spec["history_limit"]
            snapshot = self._history(scope, cutoff - 1)[0]
            if snapshot["version"] != cutoff:
                raise ValueError("missing checkpoint receipt")
            self.db.execute(
                "INSERT OR REPLACE INTO program_checkpoints VALUES(?,?,?)",
                (scope, cutoff, json.dumps(snapshot)),
            )
            self.db.execute(
                "DELETE FROM program_receipts WHERE scope=? AND version=?",
                (scope, cutoff),
            )
            if balances:
                self.db.execute(
                    "DELETE FROM program_balance_history WHERE scope=? AND version=?",
                    (scope, cutoff),
                )
        return True

    def _write_balances(self, scope, version, balances):
        raw = json.dumps(balances, sort_keys=True)
        self.db.execute(
            "INSERT OR REPLACE INTO program_balances VALUES(?,?)", (scope, raw)
        )
        self.db.execute(
            "INSERT INTO program_balance_history VALUES(?,?,?)", (scope, version, raw)
        )

    def migrate(self, session, source, *, expected_version, map_state=None):
        """Move an item to a fresh revision, retaining the old read-only history."""
        if (
            source.db is not self.db
            or source.item != self.item
            or source.app["app_id"] != self.app["app_id"]
            or source.app["revision"] == self.app["revision"]
            or source.spec.get("balances") != self.spec.get("balances")
            or type(expected_version) != int
        ):
            raise ValueError("incompatible migration")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            actor, destination = self._scope(session, "migrate")
            other, origin = source._scope(session, "migrate")
            if actor != other:
                raise PermissionError("principal mismatch")
            version, state, _ = source._load(origin)
            if (
                not version
                or version != expected_version
                or self._load(destination)[0]
                or self.db.execute(
                    "SELECT 1 FROM program_migrations WHERE origin=?", (origin,)
                ).fetchone()
            ):
                raise ValueError("stale migration")
            if "migrations" in self.spec or map_state is None:
                rules = self.spec.get("migrations", {}).get(source.app["revision"])
                if rules is None or map_state is not None:
                    raise ValueError("undeclared migration")
                result = {}
                for name, rule in rules.items():
                    if "constant" in rule:
                        result[name] = rule["constant"]
                    else:
                        field = rule["from"]
                        if set(rule["values"]) != set(
                            source.spec["domains"].get(field, [])
                        ):
                            raise ValueError("incomplete migration mapping")
                        result[name] = rule["values"][state[field]]
            else:
                result = map_state(deepcopy(state))
            domains = self.spec["domains"]
            if (
                type(result) != dict
                or result.keys() != domains.keys()
                or any(v not in domains[k] for k, v in result.items())
                or not valid(self.spec, result)
            ):
                raise ValueError("invalid migrated state")
            body = json.dumps(result, sort_keys=True)
            self.db.execute(
                "INSERT INTO program_states VALUES(?,1,?,?)", (destination, body, "[]")
            )
            self.db.execute(
                "INSERT INTO program_receipts VALUES(?,1,?,?,?,?)",
                (destination, actor, "@migration", json.dumps(state), body),
            )
            self.db.execute(
                "INSERT INTO program_migrations VALUES(?,?,?)",
                (origin, destination, version),
            )
            if self.spec.get("balances"):
                self._write_balances(destination, 1, source._balances(origin))
            self.db.commit()
            return True
        except BaseException:
            self.db.rollback()
            raise
