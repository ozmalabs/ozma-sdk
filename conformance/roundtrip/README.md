# Native round-trip conformance

Run `python3 conformance/roundtrip/check.py` from the SDK root, or append a
runtime adapter command and its arguments. Each operation runs in a fresh
process: `adapter import DIALECT` receives native bytes on stdin and returns
serialized IR on stdout; `export` and `observe` receive only that IR. Do not
use shared files, network state or remembered source to complete an export.
`observe` returns JSON with the catalogued observations at their JSON pointers.
Reject an unsupported export with status 2 and empty stdout. Diagnostics go
to stderr. A runtime claiming interpretation fidelity should derive observations
from its native validator, interpreter or compiler and report which it exercised.

`profiles.json` declares the equality rule for each vector. All current cases
require source bytes; `json-value` permits only lexical differences for profiles
that expressly allow them. Arrays remain ordered and unknown members count.
The SDK reference preserves lexical JSON terms and validates against the named
schemas. It observes document values, not device execution or rendered pixels.
The SVD vector covers the native partial-import JSON, not recovery of original
XML. Display-definition coverage is authored JSON, not the compiled protobuf.
The core suite additionally injects an unknown required term into each SDK
reference IR and requires refusal without partial output. An external runtime
with another IR encoding needs an equivalent unrepresentable-term vector.
