# Representation providers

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
