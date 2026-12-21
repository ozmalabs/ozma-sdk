# Representation providers

`capability_catalog.describe(path, code_suffixes=...)` combines installed code
providers, host language extensions and document providers. `envelope` labels
the graph revision, authority and revision-local addresses. Unbound resources
have a null ID. The provider package and release are recorded when entry-point
metadata is available. This metadata does not authenticate the package.

Operation declarations are enforced before rendering. Use `string`, `integer`,
`number`, `boolean`, `array`, `object`, `zero-based integer`, or `string or heading path`;
prefix optional fields with `optional `. Unknown and absent required fields are
refused. Inspect `input_schemas` for the generated JSON schemas. Providers still
validate semantic conditions and output fidelity. The read-only `.xlsx` provider
requires defusedxml and supports the SDK's bounded rectangular single-sheet
profile. It does not evaluate formulas.

For local execution, `delta_edits.EditLog` uses `Changes` and `Ledger` to
record desired effects separately from observations. Callers authenticate
actors, enforce preview pins and serialize prepare/execute/recovery. The SDK
does not execute filesystem changes. `history`, `graph_at` and `graph_view`
are trusted-host read APIs. Authorize those reads before exposing data.
`record_provider.RecordProvider` demonstrates conditional non-file changes
within a single SQLite transaction. It assumes a private, trusted database;
supply host authorization and admission callbacks before serving other users.

`ozma_sdk.representations.resolve('report.docx').capabilities()` lists the format, byte limit, actions and operation fields without opening the document. `Resource(path, data)` pins the exact bytes with SHA-256. `inspect()` and `observe()` return the revision, format and graph. `validate()` checks that the provider can interpret the graph. `preview(ops, expected=revision)` (also `propose`) renders candidate bytes and a detached review report. Only the host can apply, persist history, admit or execute changes. Parsing a graph does not prove semantic correctness.

The built-ins support Markdown heading sections, frontmatter and spans, plus direct plain Word paragraph runs (`lxml` required). Existing Word revisions, fields and signed packages retain the restrictions of `delta_word_patch`. Code syntax providers continue to use `ozma.code_graph.v1`.

Install a trusted package into the application's Python environment and restart:

```toml
[project.entry-points."ozma.representation.v1"]
labels = "labels_provider:make"
```

```python
from types import SimpleNamespace

def inspect(data):
    return {'labels': data.decode('utf-8').splitlines()}

def render(data, ops):
    lines = inspect(data)['labels']
    for op in ops:
        i = op['index']
        if type(i) is not int or not 0 <= i < len(lines) or lines[i] != op['before']:
            raise ValueError('stale label')
        if not op['after'] or len(op['after'].splitlines()) != 1 or op['after'].splitlines()[0] != op['after']:
            raise ValueError('expected a single label')
        lines[i] = op['after']
    return ('\n'.join(lines) + '\n').encode(), ops, 'Updated labels'

def make():
    fields = {'index': 'integer', 'before': 'string', 'after': 'string'}
    return SimpleNamespace(name='labels', limit=65536, inspect=inspect,
                           operations={'rename_label': fields}, render=render)
```

The extension is the entry point name without a dot. Names must be unique. A read-only provider supplies empty operations and no renderer. Renderers must validate their inputs and preserve content according to the format's contract. The example uses canonical LF-terminated lines. Field descriptions are discovery metadata, not an authorization policy. Providers run in-process with host privileges. Do not install packages from untrusted workspaces. No shell commands or target repository imports are part of the protocol.
