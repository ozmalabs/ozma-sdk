"""Bounded finite-state Application IR and a transactional reference owner."""

import json
from copy import deepcopy

from .program_intent import plan
from .widget_intent import identifier, validate_records

SCHEMA = "org.ozma.program-transitions/1"


def compile_transitions(intent, spec):
    if (
        type(spec) != dict
        or set(spec) != {"schema", "domains", "initial", "transitions", "forbidden"}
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
    commands = {c["id"] for c in intent["controls"] if c["activation"] == "discrete"}
    actions = spec["transitions"]
    if type(actions) != dict or not actions or actions.keys() - commands:
        raise ValueError("unknown transition")
    for key, action in actions.items():
        if type(action) != dict or set(action) != {"when", "set", "invalidate"}:
            raise ValueError("invalid transition")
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
        self, db, records, principal_for_session, authorize, *, item="default"
    ):
        self.db = db
        self.records = validate_records(records)
        self.app = self.records["application"]
        self.spec = self.app["transitions"]
        self.item = identifier(item)
        self.identity = principal_for_session
        self.authorize = authorize
        db.execute(
            "CREATE TABLE IF NOT EXISTS program_states(scope TEXT PRIMARY KEY,version INTEGER,state TEXT,completed TEXT)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS program_receipts(scope TEXT,version INTEGER,actor TEXT,command TEXT,before_state TEXT,after_state TEXT,PRIMARY KEY(scope,version))"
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

    def _scope(self, session, operation):
        actor = self.identity(session)
        if (
            type(actor) != str
            or not actor.strip()
            or len(actor) > 256
            or self.authorize(actor, operation) is not True
        ):
            raise PermissionError("denied")
        return actor, json.dumps(
            [actor, self.app["app_id"], self.app["revision"], self.item]
        )

    def _load(self, scope):
        row = self.db.execute(
            "SELECT version,state,completed FROM program_states WHERE scope=?", (scope,)
        ).fetchone()
        if row is None:
            return 0, deepcopy(self.spec["initial"]), set()
        return row[0], json.loads(row[1]), set(json.loads(row[2]))

    def _facts(self, state, completed):
        return {"completed." + k: True for k in completed} | {
            "eligible." + k: matches(state, t["when"])
            and valid(self.spec, state | t["set"])
            for k, t in self.spec["transitions"].items()
        }

    def read(self, session):
        _, scope = self._scope(session, "read")
        version, state, completed = self._load(scope)
        return dict(version=version, state=state, facts=self._facts(state, completed))

    def receipt_count(self, session):
        _, scope = self._scope(session, "read")
        return self.db.execute(
            "SELECT count(*) FROM program_receipts WHERE scope=?", (scope,)
        ).fetchone()[0]

    def execute(self, session, request, *, expected_version):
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
        self.db.execute("BEGIN IMMEDIATE")
        try:
            actor, scope = self._scope(session, task["operation"])
            version, state, completed = self._load(scope)
            groups = plan(self.records, state=self._facts(state, completed))
            if version != expected_version or not any(
                i["enabled"] and i["id"] == key for g in groups for i in g["items"]
            ):
                self.db.rollback()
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
            self.db.commit()
            return True
        except BaseException:
            self.db.rollback()
            raise
