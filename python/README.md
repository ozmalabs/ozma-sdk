# Ozma SDK for Python

Install from a pinned SDK checkout (`python -m pip install ./python` from the
SDK root). No runtime dependencies are required.
The Python package has not yet been published to a package index.

- [`repository_context`](https://github.com/ozmalabs/ozma-sdk/blob/main/spec/prose/profiles/repository-context.md): packaged
  native `repository-context/draft-1` service declaration, v1 validation, and
  a pinned loopback HTTPS client for the `taskContext` operation.
- [`inference_contract`](https://github.com/ozmalabs/ozma-sdk/blob/main/docs/graph-only-inference.md): shared graph-only inference validators and wire
  artifacts. No inference transport, authorization, or dispatch is implemented
  by this package.

```python
from ozma_sdk.repository_context import RepositoryContextClient

client = RepositoryContextClient(
    "https://127.0.0.1:8765", token=local_grant,
    certificate_sha256=provider_pin, repository_id=checkout_root,
)
context = client.task_context("find the retry loop", budget_tokens=800)
if context["ok"]:
    for item in context["items"]:
        print(item["snippet"]["path"])
```

To qualify a local provider checkout, use separate environments so the SDK
consumer cannot import Ozagia. Run from the SDK root (POSIX):

```sh
python3.12 -m venv /path/to/sdk-env
python3.12 -m venv /path/to/provider-env
/path/to/sdk-env/bin/python -m pip install ./python 'jsonschema>=4.22,<5'
/path/to/provider-env/bin/python -m pip install /path/to/ozagia
OZAGIA_PYTHON=/path/to/provider-env/bin/python /path/to/sdk-env/bin/python \
  -m unittest discover -s conformance/suites/core -p test_repository_context.py -v
```
