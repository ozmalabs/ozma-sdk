# SPDX-License-Identifier: MIT
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ozma_sdk import Package, ozmapack_joint_comparison as jc
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_reader import LeafPlan, leaf_reader


class MeasuredPeak(unittest.TestCase):
    def test_transient_hit_in_joint_observation(self):
        page = b'a' * 4096
        data = page * 2 + b'z'
        pool = {}
        with TemporaryDirectory() as tmp:
            thin = Path(tmp) / 'thin'
            with Package.create(Path(tmp) / 'src', package_id='peak') as p:
                with p.workspace(expected=p.head) as w:
                    rev = w.put('r', data, layout='paged')
                source = jc.Source(p.id, p.head, Pin(p.head, 'r', 'native', rev), p.resolve('r').root)
                snapshot = jc.measure_layouts(p, source, layouts=('paged',), max_bytes=len(data),
                                              max_blocks=8, max_operations=32)
                p.thin(thin, publish=pool.__setitem__)
            attempts = []

            def fetch(key, n):
                attempts.append(n)
                return pool[key]

            reader = leaf_reader(authorize=pool.__contains__, plan=lambda k: LeafPlan(len(pool[k]), (k,)), fetch=fetch)
            with Package.open(thin, blocks=reader) as p:
                p.enable_block_cache(max_bytes=4096, authorize=pool.__contains__, admit=lambda k, n: True)
                self.assertEqual(p.resolve('r').read(0, len(data)), data)
                info = p.block_cache_info()
                peak = p.block_cache_peak_bytes()
                provided = p.block_cache_traffic()['provider_bytes']
            self.assertEqual((info['hits'], info['resident_bytes'], peak, attempts), (1, 1, 4096, [4096, 1]))
            token = lambda label: sha256(label.encode()).hexdigest()
            work = jc.Workload(source, token('cold full range'), token('all live'), 4096, 1, len(data))
            pair = jc.Pair('paged', source.root, source.root, token('shared all'), token('one copy per digest'))
            calls = info['fetches']
            obs = jc.Observation(work, pair, True, 1, len(data), calls + info['hits'], info['hits'], calls,
                                 calls, provided, len(attempts), 0, sum(attempts), sum(attempts), peak, 0)
            caps = jc.Costs(0, 0, 0, 0, 2, 2, 4097, 2, 4097, 4097, 4096)

            def compare(row, limits):
                return jc.compare_pairs(snapshot, work, candidates=(pair,), observations=(row,),
                                        objective='peak_bytes', ceilings=limits)

            self.assertEqual(compare(obs, caps).minima, (pair,))
            self.assertEqual(compare(obs, replace(caps, peak_bytes=4095)).outcome, 'infeasible')
            with self.assertRaisesRegex(ValueError, 'inconsistent provider traffic'):
                compare(replace(obs, peak_bytes=info['resident_bytes']), caps)
