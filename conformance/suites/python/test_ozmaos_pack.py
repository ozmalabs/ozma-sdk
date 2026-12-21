# SPDX-License-Identifier: MIT
import io
import pytest
from ozma_sdk.ozmaos_pack import release, release_id, verify_release


def test_release_closure():
    args = dict(
        profile="application", identity="org.example.demo", version="1", target="linux"
    )
    index = release(resources={"artifact": io.BytesIO(b"a")}, **args)
    assert verify_release(index, {"artifact": io.BytesIO(b"a")}, **args) == release_id(
        index
    )
    for data in ({"artifact": io.BytesIO(b"b")}, {"other": io.BytesIO(b"a")}):
        with pytest.raises(ValueError):
            verify_release(index, data, **args)
    with pytest.raises(ValueError):
        verify_release(
            index, {"artifact": io.BytesIO(b"a")}, **{**args, "target": "windows"}
        )
