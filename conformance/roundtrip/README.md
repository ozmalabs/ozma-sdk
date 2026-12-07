# Native round-trip conformance

Run `python3 conformance/roundtrip/check.py` from the SDK root, or append a
runtime adapter command and its arguments. Each operation runs in a fresh
process: `adapter import DIALECT` receives native bytes on stdin and returns
serialized IR on stdout; `export` and `observe` receive only that IR. Do not
use shared files, network state or remembered source to complete an export.
`observe` returns JSON with the catalogued observations at their JSON pointers.
Refuse an unsupported import or export with status 2 and empty stdout.
Diagnostics go to stderr.

## Outcomes

The check prints a JSON report with three separate outcomes per profile and
exits 1 if any outcome is `fail`.

| Outcome | Pass condition |
|---|---|
| `source-recovery` | `fixture` imports and exports to a result equal under the profile's `equality` rule. |
| `interpretation` | `observe` returns the catalogued values for `fixture` and for the `probe` vector, whose values differ. Reported as `qualified` only when the adapter declares an evidence source; otherwise `self-reported`. |
| `reject-rather-than-drop` | Every native `reject` vector is refused, and export to `example.unsupported/<dialect>` is refused. Fails if `fixture` cannot be imported, since the cross-dialect check then cannot run. |

`profiles.json` declares the equality rule for each vector. All current cases
require source bytes; `json-value` permits only lexical differences for profiles
that expressly allow them. Arrays remain ordered and unknown members count.

### Interpretation evidence

`adapter evidence DIALECT` (empty stdin) may print
`{"kind": "validator" | "interpreter" | "compiler" | "renderer", "name": "..."}`
naming the component that produced its `observe` output, for example a
validator name and version. A nonzero exit or empty output means no declaration;
the outcome is then `self-reported`. A malformed declaration fails.

The declaration is attestation, not proof. The probe vector rejects
observations that are constant or remembered rather than derived from the
supplied IR, but the suite cannot verify that a named validator, interpreter
or renderer actually ran. A qualified result means "derived observations
under a declared source"; independent evidence of that component's behaviour
is separate. The SDK reference adapter reads document values and declares
none, so it reports `self-reported`.

### Reject vectors

Each `reject` entry is a native document identical to an accepted fixture
except for one required construct the profile does not recognise: `construct`
is its JSON pointer and `token` its literal text. An unknown enum value,
operation or member stands in for a future obligation. The vector passes if
the adapter refuses at import (status 2, empty stdout), or imports and then
refuses at export. It fails if the export omits the construct, changes any
bytes, or reproduces it unchanged: carrying an unrecognised obligation through
without interpreting it counts as acceptance. Any other exit status fails.

## Scope

Text profiles (`codec: text`: `tmux-conf/3`, `alacritty-toml/0.13`,
`ssh-config/1`, `systemd-unit/1`) lower each line to a term; their reject
vectors add one line and `construct` names it (`line N`). Their observations
are the replacement mapping in `tools/terminal_graph.py` or, for systemd
units, the bounded reader in `tools/service_dispatch.py`, so a reference
import also refuses any directive that mapping cannot honour.


The SDK reference preserves lexical JSON terms and validates against the named
schemas. `display-definition-json/1` has no SDK schema; the reference checks
only its field types against `ozma.v1.ValueType`, which is what its reject
vector exercises. It observes document values, not device execution or
rendered pixels. The SVD vector covers the native partial-import JSON, not
recovery of original XML. Display-definition coverage is authored JSON, not the
compiled protobuf.

The core suite runs the reference adapter and deliberately faulty adapters
(`conformance/suites/core/roundtrip_adapters/faulty.py`): one that drops
unknown constructs, one that passes them through, one that declares an interpreter but
observes a remembered fixture (caught by the probe), and undeclared and declared
observers. Tests also pin that each reject vector differs from its fixture only
at `construct`, that the reference rejects it naming `token`, and that each
probe changes at least one observed value. Adapter timeouts and launch failures
are reported as failed outcomes. It also injects an unknown term into the SDK reference IR encoding;
that test is specific to the reference encoding, and external adapters are
covered by the native reject vectors above.
