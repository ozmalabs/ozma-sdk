# SPDX-License-Identifier: MIT
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ozma_sdk.ozmapack import CHUNK, PAGE, Package, _leaf
from ozma_sdk.ozmapack_reader import LeafPlan, XorGroup, Unavailable, leaf_reader


def split(raw):
    half = (len(raw) + 1) // 2
    a, b = raw[:half], raw[half:].ljust(half, b"\0")
    return a, b, bytes(x ^ y for x, y in zip(a, b))


def group(label):
    return XorGroup(label, tuple(label + str(i) for i in range(3)))


class Fixture:
    def __init__(self):
        self.plans = {}
        self.storage = {}
        self.calls = []
        self.denied = set()
        self.grant = True

    def fetch(self, location, n):
        self.calls.append((location, n))
        if location in self.denied:
            raise PermissionError("location denied")
        if location not in self.storage:
            raise Unavailable("absent")
        return self.storage[location]

    def authorize(self, key):
        if self.grant is not True:
            return self.grant
        p = self.plans[key]
        return any(loc in self.storage for loc in p.copies) or any(
            sum(x in self.storage for x in g.slots) >= 2 for g in p.groups
        )

    def reader(self, **kwargs):
        return leaf_reader(authorize=self.authorize, plan=self.plans.__getitem__, fetch=self.fetch, **kwargs)


class Direct(unittest.TestCase):
    def test_every_pair_and_length(self):
        for n in (0, 1, 2, 3, 1001, 4096, CHUNK - 1, CHUNK):
            raw = bytes((i * 13 + 31) % 256 for i in range(n))
            key = _leaf(raw)
            for missing in range(3):
                f = Fixture()
                g = group("g")
                f.storage.update(zip(g.slots, split(raw)))
                del f.storage[g.slots[missing]]
                f.plans[key] = LeafPlan(n, groups=(g,))
                self.assertEqual(f.reader()(key), raw)
                self.assertTrue(all(length == (n + 1) // 2 for _, length in f.calls))
                self.assertLessEqual(len(f.calls), 3)

    def test_bad_piece_isolated_and_correct_pair_retried(self):
        raw = b"oddly"
        key = _leaf(raw)
        g = group("a")
        for bad in range(3):
            for value in (b"", b"junk", b"XXX"):
                f = Fixture()
                f.storage.update(zip(g.slots, split(raw)))
                f.storage[g.slots[bad]] = value
                f.plans[key] = LeafPlan(len(raw), ("missing", "short", "wrong"), (g,))
                f.storage.update(short=b"x", wrong=b"abcde")
                self.assertEqual(f.reader()(key), raw)
                self.assertEqual(len(f.calls), 5 if bad == 2 else 6)

    def test_padding_length_and_invalid_output(self):
        f = Fixture()
        key = _leaf(b"abc")
        g = group("a")
        f.storage.update(a0=b"ab", a1=b"cx")
        f.plans[key] = LeafPlan(3, groups=(g,))
        with self.assertRaises(Unavailable):
            f.reader()(key)
        f.plans[key] = LeafPlan(2, ("wrong",))
        f.storage["wrong"] = b"abc"
        with self.assertRaises(Unavailable):
            f.reader()(key)
        f.storage["wrong"] = False
        with self.assertRaises(TypeError):
            f.reader()(key)

    def test_groups_cannot_be_combined(self):
        f = Fixture()
        raw = b"12345"
        key = _leaf(raw)
        a, b = group("a"), group("b")
        d0, d1, parity = split(raw)
        f.plans[key] = LeafPlan(5, groups=(a, b))
        f.storage.update(a0=d0, a1=b"bad", b1=d1, b2=b"bad")
        with self.assertRaises(Unavailable):
            f.reader()(key)
        f.storage["b2"] = parity
        self.assertEqual(f.reader()(key), raw)
        f.plans[key] = LeafPlan(5, groups=(XorGroup("a", (None, None, "a2")), b))
        f.calls.clear()
        self.assertEqual(f.reader()(key), raw)
        self.assertEqual(f.calls, [("b0", 3), ("b1", 3), ("b2", 3)])

    def test_denial_stops_before_alternatives(self):
        f = Fixture()
        key = _leaf(b"abc")
        f.storage["ok"] = b"abc"
        f.plans[key] = LeafPlan(3, ("missing", "deny", "ok"))
        f.denied.add("deny")
        for value in (False, 1, None):
            f.grant = value
            with self.assertRaises(PermissionError):
                f.reader()(key)
        self.assertFalse(f.calls)
        f.grant = True
        with self.assertRaises(PermissionError):
            f.reader()(key)
        self.assertEqual(f.calls, [("missing", 3), ("deny", 3)])
        grant = iter([True, True, False])
        f.calls.clear()
        r = leaf_reader(authorize=lambda _: next(grant), plan=f.plans.get, fetch=f.fetch)
        with self.assertRaises(PermissionError):
            r(key)
        self.assertEqual(f.calls, [("missing", 3)])
        f.plans[key] = LeafPlan(3, groups=(group("a"), group("b")))
        f.storage.update(zip(group("b").slots, split(b"abc")))
        f.denied.add("a1")
        f.calls.clear()
        with self.assertRaises(PermissionError):
            f.reader()(key)
        self.assertEqual(f.calls, [("a0", 2), ("a1", 2)])

    def test_callback_errors_are_terminal(self):
        def fail(*_):
            raise PermissionError("denied")

        f = Fixture()
        key = _leaf(b"x")
        f.storage["ok"] = b"x"
        f.plans[key] = LeafPlan(1, ("a", "ok"))
        for kwargs in (dict(authorize=fail), dict(plan=fail)):
            opts = dict(authorize=f.authorize, plan=f.plans.get, fetch=f.fetch)
            opts.update(kwargs)
            with self.assertRaises(PermissionError):
                leaf_reader(**opts)(key)
        self.assertFalse(f.calls)

        def broken(*_):
            raise OSError("unspecified failure")

        with self.assertRaisesRegex(OSError, "unspecified failure"):
            leaf_reader(authorize=f.authorize, plan=f.plans.get, fetch=broken)(key)

    def test_exact_budget_and_invalid_plans(self):
        f = Fixture()
        key = _leaf(b"abc")
        f.storage["ok"] = b"abc"
        f.plans[key] = LeafPlan(3, ("miss", "bad", "ok"))
        f.storage["bad"] = b"xyz"
        with self.assertRaisesRegex(Unavailable, "budget"):
            f.reader(max_fetches=2)(key)
        self.assertEqual(len(f.calls), 2)
        self.assertEqual(f.reader(max_fetches=3)(key), b"abc")
        for n in (0, True, 33, -1):
            with self.assertRaises(ValueError):
                f.reader(max_fetches=n)
        g = group("a")
        b = group("b")
        for spec in (
            LeafPlan(-1),
            LeafPlan(True),
            LeafPlan(CHUNK + 1),
            LeafPlan(1, ("x",) * 33),
            LeafPlan(1, ("x", "x")),
            LeafPlan(1, groups=(g, replace(b, identity="a"))),
            LeafPlan(1, ("a0",), (g,)),
            LeafPlan(1, groups=(XorGroup("x", ("z",)),)),
        ):
            with self.assertRaises(ValueError):
                leaf_reader(authorize=lambda _: True, plan=lambda _: spec, fetch=self.fail)(key)

    def test_single_budget_across_copies_and_groups(self):
        f = Fixture()
        raw = b"example"
        key = _leaf(raw)
        a, b = group("a"), group("b")
        f.plans[key] = LeafPlan(len(raw), ("missing",), (a, b))
        f.storage.update(zip(b.slots, split(raw)))
        with self.assertRaisesRegex(Unavailable, "budget"):
            f.reader(max_fetches=5)(key)
        self.assertEqual(f.calls, [("missing", 7), ("a0", 4), ("a1", 4), ("a2", 4), ("b0", 4)])
        f.calls.clear()
        self.assertEqual(f.reader(max_fetches=6)(key), raw)
        self.assertEqual(len(f.calls), 6)


class Thin(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        source = Path(tmp.name) / "local"
        self.path = Path(tmp.name) / "thin"
        self.raw = b"Z" * PAGE + bytes(range(256)) * 16 + b"last odd tail"
        self.keys = [_leaf(self.raw[i : i + PAGE]) for i in range(0, len(self.raw), PAGE)]
        self.f = Fixture()

        def publish(key, buf):
            i = self.keys.index(key)
            g = group(str(i) + "-")
            if not i:
                self.f.plans[key] = LeafPlan(len(buf), ("lost", "full"))
                self.f.storage["full"] = buf
            else:
                self.f.plans[key] = LeafPlan(len(buf), ("invalid",) if i == 1 else (), (g,))
                self.f.storage.update(zip(g.slots, split(buf)))
                del self.f.storage[g.slots[i - 1]]

        with Package.create(source, package_id="thin-fixture") as p:
            with p.workspace(expected=p.head) as w:
                self.rev = w.put("x", self.raw, layout="paged")
            self.head = p.head
            p.thin(self.path, publish=publish)
        source.unlink()
        self.f.storage["invalid"] = bytes(PAGE)
        self.p = Package.open(self.path, blocks=self.f.reader())
        self.addCleanup(self.p.close)
        self.r = self.p.resolve("x", at=self.head)
        self.assertEqual(self.r.revision, self.rev)
        self.assertEqual(self.p.db.execute("SELECT hash FROM blocks").fetchall(), [(self.r.root,)])

    def test_cross_leaf_and_whole_resource(self):
        for start, size in ((PAGE - 3, 19), (PAGE * 2 - 5, 30), (0, len(self.raw)), (len(self.raw), 1)):
            self.assertEqual(self.r.read(start, size), self.raw[start : start + size])
        self.p.verify(expected=self.head)

    def test_hydrated_tree_is_readable_without_implied_protection(self):
        from ozma_sdk.ozmapack_dependencies import Pin
        from ozma_sdk.ozmapack_protection import assess_resource
        from ozma_sdk.ozmapack_requirements import Request

        target = self.path.with_name("recovered")
        self.p.standalone(target)
        self.f.storage.clear()
        with Package.open(target) as local:
            local.verify(expected=self.head)
            item = local.resolve("x")
            self.assertEqual(item.read(0, len(self.raw)), self.raw)
            report = assess_resource(
                local, local.id, Request(Pin(self.head, "x", "native", self.rev), None),
                scopes=("ram",), bindings=(), observations=(), now=5, losses=1,
            )
            self.assertEqual(report["recovery"], "unproven")
            self.assertEqual(set(report["recovery_gaps"]), {item.root, *self.keys})

    def test_failure_is_local(self):
        self.f.storage["1-1"] = bytes(PAGE // 2)
        with self.assertRaises(Unavailable):
            self.r.read(PAGE - 2, 8)
        self.assertEqual(self.r.read(0, 4), b"ZZZZ")
        self.assertEqual(self.r.read(PAGE * 2, 50), self.raw[PAGE * 2 :])

    def test_denied_second_leaf_does_not_retry(self):
        f = self.f
        f.denied.add("1-1")
        b = group("alternate")
        f.storage.update(zip(b.slots, split(self.raw[PAGE : PAGE * 2])))
        spec = f.plans[self.keys[1]]
        f.plans[self.keys[1]] = replace(spec, groups=spec.groups + (b,))
        with self.assertRaises(PermissionError):
            self.r.read(PAGE - 1, PAGE + 2)
        self.assertEqual([loc for loc, _ in f.calls], ["lost", "full", "invalid", "1-0", "1-1"])
        self.assertEqual(self.r.read(0, 1), b"Z")

    def test_cache_eviction_denial_and_missing_origin(self):
        self.p.enable_block_cache(max_bytes=PAGE, authorize=self.f.authorize, admit=lambda *_: True)
        info = self.p.block_cache_info
        for _ in range(2):
            self.assertEqual(self.r.read(PAGE, 8), self.raw[PAGE : PAGE + 8])
        self.assertEqual(info()["hits"], 1)
        self.assertEqual(self.r.read(0, 1), b"Z")
        self.assertEqual(info()["resident"], (self.keys[0],))
        self.assertEqual(self.r.read(PAGE, 8), self.raw[PAGE : PAGE + 8])
        self.assertEqual(info()["fetches"], 3)
        self.assertTrue(self.p.evict_block(self.keys[1]))
        self.assertEqual(self.r.read(PAGE, 8), self.raw[PAGE : PAGE + 8])
        n = len(self.f.calls)
        self.f.grant = False
        with self.assertRaises(PermissionError):
            self.r.read(PAGE, 8)
        self.assertEqual(len(self.f.calls), n)
        self.assertFalse(info()["resident"])
        self.f.grant = True
        self.assertEqual(self.r.read(0, 1), b"Z")
        del self.f.storage["full"]
        with self.assertRaises(PermissionError):
            self.r.read(0, 1)
        self.assertFalse(info()["resident"])

    def test_stale_presence_hit_does_not_prove_origin_recovery(self):
        f, key = self.f, self.keys[0]
        present = f.authorize(key)
        checks = []

        def live(k):
            checks.append(k)
            return f.grant is True and k == key and present

        reader = leaf_reader(authorize=live, plan=f.plans.__getitem__, fetch=f.fetch)
        with Package.open(self.path, blocks=reader) as warm:
            warm.enable_block_cache(max_bytes=PAGE, authorize=live, admit=lambda *_: True)
            item = warm.resolve("x", at=self.head)
            self.assertEqual(item.read(0, 1), self.raw[:1])
            del f.storage["full"]  # Fault injection: presence snapshot is now stale.
            f.calls.clear()
            checks.clear()
            self.assertEqual(item.read(0, PAGE), self.raw[:PAGE])
            self.assertEqual(checks, [key])
            self.assertEqual(f.calls, [])
            self.assertEqual(warm.block_cache_info()["hits"], 1)

            with Package.open(self.path, blocks=reader) as cold:
                with self.assertRaises(Unavailable):
                    cold.resolve("x", at=self.head).read(0, PAGE)
            self.assertEqual(f.calls, [("lost", PAGE), ("full", PAGE)])
            self.assertEqual(warm.block_cache_info()["resident"], (key,))

            present = f.authorize(key)
            checks.clear()
            f.calls.clear()
            with self.assertRaises(PermissionError):
                item.read(0, PAGE)
            self.assertEqual(checks, [key])
            self.assertEqual(f.calls, [])
            self.assertFalse(warm.block_cache_info()["resident"])

    def test_bad_leaf_never_admitted(self):
        self.p.enable_block_cache(max_bytes=PAGE, authorize=self.f.authorize, admit=lambda *_: True)
        self.f.storage["full"] = bytes(PAGE)
        with self.assertRaises(Unavailable):
            self.r.read(0, 1)
        self.assertEqual(self.p.block_cache_info()["admissions"], 0)
        self.assertFalse(self.p.block_cache_info()["resident"])
