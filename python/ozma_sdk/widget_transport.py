"""One authenticated HTTPS pull per host-scheduled worker invocation."""

import http.client
import ssl
import tempfile
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit

from .widget_sync import MAX_BYTES, apply


def pull(
    store,
    url,
    *,
    token,
    pin,
    expected_bases,
    authorize,
    conflict_dir,
    history=None,
    cafile=None,
):
    """The host selects a trusted peer URL and independent OzmaPack pin.

    Run off the UI thread with a worker-owned store. No redirects or proxies.
    """
    peer = urlsplit(url)
    if (
        peer.scheme != "https"
        or not peer.hostname
        or peer.username is not None
        or peer.fragment
        or peer.query
        or not peer.path.startswith("/")
        or peer.path.startswith("//")
    ):
        raise ValueError("absolute HTTPS endpoint required")
    if (
        type(token) != str
        or not token
        or len(token) > 4096
        or not token.isascii()
        or not token.isprintable()
        or " " in token
    ):
        raise ValueError("invalid credential")
    bases = deepcopy(expected_bases)

    def check(action):
        if (
            authorize(store.principal, store.app_id, action, url, pin, deepcopy(bases))
            is not True
        ):
            raise PermissionError("exchange denied")

    check("connect")
    client = http.client.HTTPSConnection(
        peer.hostname,
        peer.port,
        context=ssl.create_default_context(cafile=cafile),
        timeout=10,
    )
    try:
        client.request(
            "GET",
            peer.path,
            headers={
                "Authorization": "Bearer " + token,
                "Accept": "application/octet-stream",
            },
        )
        with client.getresponse() as response:
            if (
                response.status != 200
                or response.getheader("Transfer-Encoding")
                or response.getheader("Content-Encoding")
                or response.length is None
                or not 0 < response.length <= 4 * MAX_BYTES
            ):
                raise ValueError("invalid peer response")
            content = response.read()
    finally:
        client.close()
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "peer.ozro"
        path.write_bytes(content)
        check("import")
        return apply(
            store,
            path,
            pin=pin,
            expected_bases=bases,
            conflict_dir=conflict_dir,
            history=history,
            authorize=True,
        )
