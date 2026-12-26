# SPDX-License-Identifier: MIT
"""Measure peak cache occupancy without sampling inside callbacks."""
import pytest

from ozma_sdk import Package


def test_lifetime_peak(tmp_path):
    page = b'a' * 4096
    pool = {}
    thin = tmp_path / 'thin'
    with Package.create(tmp_path / 'local', package_id='peak') as p:
        with p.workspace(expected=p.head) as w:
            w.put('r', page * 3, layout='paged')
            w.put('s', b'x')
        p.thin(thin, publish=pool.__setitem__)
    ids = {raw: key for key, raw in pool.items()}
    allowed = set(pool)
    opts = dict(max_bytes=4097, authorize=allowed.__contains__, admit=lambda k, n: True,
                admit_range=lambda k, n, pos, count: n == count,
                partitions={'page': 4096, 'tail': 1}, claims=((ids[page], 'page'), (ids[b'x'], 'tail')))
    with Package.open(thin, blocks=pool.__getitem__) as p:
        assert p.block_cache_peak_bytes() is None
        p.enable_block_cache(**opts)
        assert p.block_cache_peak_bytes() == 0
        r = p.resolve('r')
        assert r.read(0, 8193) == page * 2 + b'a'
        assert p.block_cache_info()['resident_bytes'] == 0
        assert p.block_cache_peak_bytes() == 4096
        assert p.resolve('s').read(0, 1) == b'x'
        assert p.block_cache_peak_bytes() == 4096
        assert r.read(0, 4096) == page
        assert p.block_cache_peak_bytes() == 4097
        allowed.remove(ids[page])
        with pytest.raises(PermissionError):
            r.read(0, 4096)
        assert p.block_cache_info()['resident_bytes'] == 1
        p.clear_block_cache()
        assert p.block_cache_peak_bytes() == 4097
    assert p.block_cache_peak_bytes() is None
    with Package.open(thin, blocks=pool.__getitem__) as p:
        p.enable_block_cache(**opts)
        with pytest.raises(PermissionError):
            p.resolve('r').read(0, 4096)
        assert p.block_cache_peak_bytes() == 0
