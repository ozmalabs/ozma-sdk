# OzmaDelta synchronization and tiering

The [local coordinator](../../python/ozma_sdk/delta_sync.py) compares regular files by relative name and SHA-256 content. Both endpoints must be trusted, disjoint, stable local directory trees. Stop concurrent writers and keep plans, receipts and control files outside both trees. Use the same endpoint order, tiers and engine at plan and apply time. Native local copy needs Python 3.11+. The optional `rsync` and `rclone` engines use installed executables on PATH. No remote configuration or credentials are required.

```sh
export PYTHONPATH="$PWD/python"
work=$(mktemp -d)
mkdir "$work/a" "$work/b"
echo alpha > "$work/a/first"
echo beta > "$work/b/second"
sync_views() { python3 -m ozma_sdk.delta_sync "$work/a" "$work/b" "$@"; }
sync_views plan bisync > "$work/plan.json"
cat "$work/plan.json"
sync_views apply "$work/plan.json" > "$work/receipt.json"
echo revised > "$work/a/first"
sync_views plan bisync --previous-receipt "$work/receipt.json" > "$work/next.json"
cat "$work/next.json"
sync_views apply "$work/next.json" --allow-replace > "$work/next-receipt.json"
```

To use another engine add `--engine rsync` or `--engine rclone` **before** both `plan` and `apply`. The SDK stages one file at a time on the destination filesystem. Rsync can use an existing destination as a block basis; rclone uses `copyto` with an empty configuration. Neither tool receives mirror deletion authority. Local copy is the default. Equal files skip transfer. Staged bytes are verified against the scan before installation; staged files use owner-only mode. Plan and apply read the entire trees, even with rsync. No permissions, timestamps, hard-link topology, empty directory replication, ACLs or extended attributes are promised. Do not use for filesystem backups requiring those properties.

| Mode | Policy |
|---|---|
| `copy` | Left to right. Keep destination-only files. Replacing different bytes requires `--allow-replace`. |
| `mirror` | Match the left file set. Right-only files require `--allow-remove`. An empty source can remove every destination file. |
| `bisync` | Initially union disjoint additions and flag unequal shared paths. Thereafter use the last successful common baseline. Propagate one-sided edits or deletions, coalesce matching changes and block divergent edits including delete versus edit. |
| `tier` | Copy files whose source modification time is strictly earlier than `--modified-before-ns` (Unix nanoseconds). Specify distinct `--left-tier` and `--right-tier` labels. A different destination revision conflicts. The CLI retains the source. |

Keep the most recent **fulfilled** two-way receipt. Without a baseline a missing file is treated as an addition on the other side. A digest detects accidental damage; it cannot authenticate a plan, receipt or backend. Never apply untrusted inputs. Conflict or permission errors block the entire plan before transfers. Transfer failures can leave verified copies. On partial completion inspect `completed`, `histories` and `error`, reconcile actual effects, then replan. Index 0 denotes left, 1 right. There is no rollback, durable crash journal or guarantee across concurrent mutations. `--allow-remove` permits real unlink operations. Verify both roots and mounts before approving.

## Tier placement with the SDK

```python
from ozma_sdk.ozma_delta import Endpoint, Sync

sync = Sync(Endpoint(hot_dir, 'hot'), Endpoint(archive_dir, 'cold'))
plan = sync.plan('tier', modified_before_ns=cutoff_ns)
# Inspect plan before applying.
receipt = sync.apply(plan)
```

These are operator-labelled directories with online access. The example does not change a cloud object's storage class. For explicit relocation request `retire=True` at planning, then supply `allow_remove=True` and a trusted `select(name, sha256, source_path, target_path)` callback to `apply`. The callback must conditionally switch the provider's logical pointer and return a nonempty evidence ID. The SDK verifies both copies again before unlinking. A provider must independently authorize retirement and check holds. Existing matching copies can be selected without retransmission. On a failed or uncertain switch, keep both copies and check the actual pointer before retrying.

`receipt['histories']` contains per-file [ChangeIR copy histories](../../spec/prose/profiles/change-ir.md#storage-copies1) for tier operations. They describe only the two endpoints participating in this request. Local file identities and directory inode generations are suitable for this demonstration; they cannot prove independent failure domains, permanent storage durability, remote availability or physical erasure. Continuous watching, automatic scheduling, remote transports and provider-specific recall are outside this binding.
