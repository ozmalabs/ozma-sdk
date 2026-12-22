# Administration in OzmaDelivery

Use a dedicated test host or an operator-controlled database. Administration is a
**host-wide metadata grant**: users see the app catalogue, grant names, action
routes and history, channel names, process metrics and audit records across the
host. Grant it only to trusted operators. Payloads, checkpoint data, lease
tokens, results and reconciliation evidence stay out of the view. Lists show at
most 100 rows. Refresh fetches a new snapshot. RSS and threads describe the
delivery process; active leases describe the queue, not an inventory of OS processes.

From the SDK root, set `ROOT` to an initialized delivery directory. Install the
application once, using the same operator environment as native delivery:

```sh
export PYTHONPATH=python
python3 - "$ROOT" <<'PY'
import json, sys, tempfile
from pathlib import Path
from ozma_sdk.delivery import admit, bundle
with tempfile.TemporaryDirectory() as tmp:
    image = Path(tmp) / 'admin.ozro'
    pin = bundle(image, json.loads(Path('examples/delivery/admin.json').read_text()))['pin']
    admit(Path(sys.argv[1]), image, pin, ['admin'], ['alice'], capabilities=['admin'])
PY
python3 -m ozma_sdk.delivery admin-policy "$ROOT" --user alice
```

The last command initializes the admin tables and sets read-only access. Repeating
it replaces the user's write permissions. `--queue` allows pause, resume,
cancellation and cooperative reordering on `admin:jobs` only. `--schedule`
controls single-flight empty signals for that channel (30 seconds to 365 days).
Use `ozma-schedule "$ROOT/host.sqlite" --init` before configuring the
[timer](native-schedule.md) against that same database. The timer also processes
other due schedules and bound reports there. No command interpreter or consumer
is installed. Pending signals prevent the next occurrence until consumed or cancelled.

`--reconcile` is separately privileged and applies to **all** uncertain actions.
Check external evidence before recording completion, cancellation or a return to
ready. Returning to ready permits another execution. Decisions check the latest
receipt, and writes and audit records commit together. Revoking the application
grant clears its write permissions. Admission and grant management stay local.

Serve with the Rust host. The Python provisioning CLI manages the policy; the
Python HTTP host does not implement this administration endpoint. Test with
`PYTHONPATH=python OZMA_NATIVE_DELIVERY=/path/to/ozma-delivery python3 tools/check_admin_browser.py`
using Playwright Chromium (optional `CHROMIUM` executable override).
