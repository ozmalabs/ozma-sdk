# G02 · Offline record and operation evidence

From the SDK root in the conformance environment:

```sh
PYTHONPATH=python python -B -m pytest -q -p no:cacheprovider conformance/suites/core/test_sdk_{record_fields,record_compare,operations,operation_links}.py
```

At `b8b2373`, `sdk_record_fields.build_index()` indexed 46 fields in seven
ledger-selected records. It preserves required membership, declared bounds,
absent versus null defaults, boolean schemas, ordered composition branches
and literal inline discriminator candidates. Pointers use JSON Pointer escaping.
The candidates do not establish branch exclusivity or follow external refs.

`sdk_record_compare.compare_records()` reported no changes for each selected
record compared with itself. A separate 2,048-target cycle probe detected the
escaped `false` to `0` change and rejected a missing target. Comparison is
structural and limited to supported same-document reference scopes.

`sdk_operations.build_index()` indexed 36 operations in seven registered
service contracts. `sdk_operation_links.build_report()` found no `inputFrom`
declarations in that corpus. The cleaning fixtures separately exercised a
successful link to `/operations/start/output/properties/passId`. Wrong revisions,
duplicate producers, failure-only fields and forbidden properties stayed
unresolved. A redirected output pointer invalidated the supplied index.

Use these tools together on a clean, pinned checkout. A resolved link locates
a declaration only. Optional fields may be absent at runtime. Instance scope,
actual payload validation, wire and binding compatibility and execution
authority remain outside this evidence. No graph v1 output change is required.
For rollback, stop consuming these four derived indexes, restore their tools
and suites to the pre-G02 state at `4ea8eb8`, and reopen G02 and its dependents.
