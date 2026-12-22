import json
import tempfile
import threading
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from ozma_sdk import inference_mesh as im


def spec():
    small = dict(
        context=10000, capabilities=["code"], quality={"design": 6000, "general": 9000}
    )
    big = dict(
        context=20000,
        capabilities=["code", "vision"],
        quality={"design": 9900, "general": 9100},
    )
    account = dict(window="day", budget=20000, used=0)
    pool = dict(slots=1, busy=0, queue_ms=0, shadow_per_s=0)
    local = dict(
        model="local/chat",
        account="a",
        pool="gpu",
        system="desk",
        provider="local",
        local=True,
        input_rate=100000,
        output_rate=100000,
        ttft_ms=100,
        tokens_s=100,
        switch_ms=0,
        disclosure="full",
        enabled=True,
    )
    remote = dict(
        local,
        model="remote/pro",
        account="b",
        pool="api",
        system="server",
        provider="remote",
        local=False,
        input_rate=1000000,
        output_rate=2000000,
        tokens_s=10,
    )
    return dict(
        mesh="team",
        models={"local/chat": small, "remote/pro": big},
        accounts={"a": account, "b": account, "c": account},
        pools={"gpu": pool, "api": pool},
        offers={"one": local, "two": remote, "three": dict(remote, account="c")},
        expires_ms=100000,
    )


class Routing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = 10
        self.db = Path(tmp.name) / "db"
        self.owner = im.Mesh(self.db, clock=lambda: self.now)
        self.rev = self.owner.publish(im.materialize(**spec()), expected=None)
        self.d = dict(
            schema=im.REQUEST,
            revision=self.rev,
            id="r1",
            task="design",
            input=100,
            output=100,
            capabilities=["code"],
            deadline_ms=20000,
        )
        self.allowed = True
        self.calls = []
        self.full = dict(disclosure="full", weights={"quality": 1})

    def call(self, user, mesh, key, offer, demand):
        self.calls.append(key)
        return dict(
            id=demand["id"],
            offer=key,
            input=50,
            output=10,
            elapsed_ms=20,
            result="done",
        )

    def resource(self, **kw):
        opts = dict(
            authorize=lambda *_: self.allowed,
            permitted=lambda *_: True,
            dispatch=self.call,
            disclosure="full",
            admit=lambda *_: True,
        )
        opts.update(kw)
        return self.owner.bind("user", **opts).resolve("inference:team", "user")

    def test_classification(self):
        self.assertEqual(
            im.classify("Design a distributed scheduler")["task"], "design"
        )
        self.assertEqual(im.classify("fix tests", task="private")["task"], "private")
        self.assertEqual(im.classify("review this diff")["task"], "diff_review")
        self.assertEqual(im.classify("hello")["task"], "general")

    def test_preference_and_lock(self):
        r = self.resource()
        self.assertEqual(r.capabilities()["revision"], self.rev)
        self.assertEqual(
            r.read(self.d, policy=self.full)["route"]["binding"]["model"], "remote/pro"
        )
        for axis in ("speed", "latency", "cost", "locality"):
            self.assertEqual(
                r.read(self.d, policy=dict(self.full, weights={axis: 1}))["route"][
                    "offer"
                ],
                "one",
            )
        self.assertEqual(
            r.read(self.d, policy=dict(self.full, prefer={"account": "c"}))["route"][
                "offer"
            ],
            "three",
        )
        lock = dict(locks={"design": "remote/pro"})
        for extra in [
            dict(local_only=True),
            dict(max_cost=299),
            dict(max_latency=100),
            dict(require={"pool": "gpu"}),
        ]:
            with self.assertRaises(LookupError):
                r.propose(self.d, policy={**lock, **extra})
        self.assertFalse(self.calls)
        self.assertFalse(self.owner.usage("team"))

    def test_owner_locks_and_privacy(self):
        r = self.resource(
            locks={"design": "local/chat"},
            classify_request=lambda *_: "design",
            disclosure="none",
        )
        with self.assertRaises(PermissionError):
            r.read(dict(self.d, task="general"))
        with self.assertRaises(PermissionError):
            r.read(self.d, policy={"locks": {"design": "remote/pro"}})
        with self.assertRaises(PermissionError):
            r.read(self.d, policy=dict(self.full, require_disclosure=True))
        self.assertEqual(
            r.propose(self.d, policy=self.full),
            dict(id="r1", state="completed", result="done"),
        )
        self.assertEqual(self.calls, ["one"])
        self.allowed = False
        with self.assertRaises(PermissionError):
            r.read(self.d)

    def test_hot_swap_and_opportunity(self):
        g = spec()
        g["pools"]["api"] = dict(g["pools"]["api"], shadow_per_s=10000)
        g["offers"]["two"]["disclosure"] = "none"
        rev = self.owner.publish(im.materialize(**g), expected=self.rev)
        r = self.resource()
        with self.assertRaises(ValueError):
            r.propose(self.d)
        d = dict(self.d, revision=rev)
        self.assertEqual(
            r.read(d, policy=dict(self.full, weights={"opportunity": 1}))["route"][
                "offer"
            ],
            "one",
        )
        self.assertEqual(
            r.read(d, policy=dict(self.full, require_disclosure=True))["route"][
                "offer"
            ],
            "three",
        )
        self.assertNotIn(
            "route", r.read(d, policy=dict(self.full, require={"offer": "two"}))
        )
        with self.assertRaises(ValueError):
            self.owner.publish(im.materialize(**g), expected=self.rev)
        self.now = 100001
        with self.assertRaises(LookupError):
            r.capabilities()

    def test_account_switch_replay_usage(self):
        g = spec()
        g["accounts"]["b"] = dict(window="day", budget=300, used=0)
        self.d["revision"] = self.owner.publish(im.materialize(**g), expected=self.rev)
        r = self.resource()
        policy = dict(self.full, prefer={"account": "b"})
        a = r.propose(self.d, policy=policy)
        self.assertEqual(a["usage"]["cost"], 70)
        with self.assertRaises(ValueError):
            r.propose(self.d, policy=policy)
        self.assertEqual(
            r.propose(dict(self.d, id="r2"), policy=policy)["route"]["binding"][
                "account"
            ],
            "c",
        )
        self.assertEqual(len(self.calls), 2)
        self.assertNotIn("done", json.dumps(im.Mesh(self.db).usage("team")))

    def test_shared_contention(self):
        entered = threading.Event()
        release = threading.Event()

        def block(*args):
            entered.set()
            release.wait(5)
            return self.call(*args)

        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(
                self.resource(dispatch=block).propose, self.d, policy=self.full
            )
            try:
                self.assertTrue(entered.wait(3))
                other = self.resource().read(dict(self.d, id="r2"), policy=self.full)
                self.assertEqual(other["route"]["offer"], "one")
            finally:
                release.set()
            self.assertEqual(pending.result()["state"], "completed")

    def test_user_preferences(self):
        r = self.resource()
        saved = dict(locks={"design": "local/chat"}, min_speed=80, disclosure="full")
        rev = self.owner.preferences("team", "user", saved, expected=None)
        with self.assertRaises(ValueError):
            r.propose(self.d)
        d = dict(self.d, preferences=r.capabilities()["preferences"])
        self.assertEqual(d["preferences"], rev)
        self.assertEqual(r.read(d, policy=self.full)["route"]["offer"], "one")
        with self.assertRaises(PermissionError):
            r.read(d, policy={"locks": {"design": "remote/pro"}})
        with self.assertRaises(LookupError):
            r.read(d, policy={"min_speed": 101})
        with self.assertRaises(ValueError):
            self.owner.preferences("team", "user", {}, expected=None)
        self.owner.preferences("team", "user", {}, expected=rev)
        with self.assertRaises(ValueError):
            r.read(d)

    def test_hard_constraints_and_summary(self):
        g = spec()
        g["pools"]["gpu"] = dict(slots=2, busy=1, shadow_per_s=100, queue_ms=200)
        g["accounts"]["a"] = dict(used=15000, budget=20000, window="day")
        d = dict(
            self.d, revision=self.owner.publish(im.materialize(**g), expected=self.rev)
        )
        r = self.resource(disclosure="summary")
        for limit in ("max_opportunity", "max_contention", "max_usage"):
            with self.assertRaises(LookupError):
                r.read(d, policy={limit: 0, "local_only": True})
        result = r.propose(d, policy=dict(self.full, local_only=True))
        self.assertNotIn("route", result)
        self.assertEqual(result["estimate"]["latency"], 1300)
        self.assertEqual(result["estimate"]["usage"], 7500)
        self.assertEqual(result["estimate"]["contention"], 5000)
        self.assertEqual(result["estimate"]["opportunity"], 110)

    def test_unknown_holds_until_reconciled(self):
        r = self.resource(dispatch=lambda *_: None)
        with self.assertRaises(RuntimeError):
            r.propose(self.d, policy={"local_only": True})
        with self.assertRaises(LookupError):
            r.read(self.d, policy={"local_only": True})
        receipt = dict(id="r1", offer="one", input=50, output=10, elapsed_ms=20)
        for _ in range(2):
            self.assertEqual(self.owner.reconcile("team", "user", "r1", receipt), 6)
        with self.assertRaises(ValueError):
            self.owner.reconcile("team", "user", "r1", dict(receipt, input=40))
        self.assertEqual(
            r.read(self.d, policy={"local_only": True})["state"], "eligible"
        )

    def test_reject(self):
        with self.assertRaises(PermissionError):
            self.resource(admit=None).propose(self.d)
        for policy in [
            dict(unknown=True),
            dict(weights={"price": 1}),
            dict(weights={"cost": True}),
            dict(local_only=1),
        ]:
            with self.assertRaises(ValueError):
                self.resource().read(self.d, policy=policy)
        for bad in [dict(output=-1), dict(deadline_ms=9), dict(api_key="secret")]:
            with self.assertRaises(ValueError):
                self.resource().read(dict(self.d, **bad))
        with self.assertRaises(LookupError):
            self.resource(permitted=lambda *_: False).propose(self.d)
        with self.assertRaises(LookupError):
            self.resource().read(dict(self.d, input=90000))
        with self.assertRaises(LookupError):
            self.resource().read(dict(self.d, capabilities=["audio"]))
        g = spec()
        g["offers"]["one"]["secret"] = "refuse"
        with self.assertRaises(ValueError):
            im.materialize(**g)
