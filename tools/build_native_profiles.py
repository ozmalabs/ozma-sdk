"""Generate the two constrained admission profiles from shared intent records."""

import json
from pathlib import Path
from ozma_sdk.delivery_intent import records

root = Path(__file__).resolve().parents[1] / "rust/crates/ozma-delivery/src"
for name, kind in [("text", "notes"), ("records", "contacts")]:
    profile = records(dict(id="profile", title="Profile", kind=kind))
    (root / f"{name}-profile.json").write_text(json.dumps(profile, indent=2) + "\n")
