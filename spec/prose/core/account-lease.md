# Account leases — local host profile 1

An administrator assigns a stable account one role on one exact resource.
Each resource has one holder. A permanent assignment survives logout, restart
and changes to other assignments. It can be revoked. A temporary assignment
ends at its exclusive UTC Unix millisecond deadline. Neither assignment
authenticates a session or grants access to other resources.

```python
from ozma_sdk.delta_account_lease import AccountLeases

host = AccountLeases(
    private_db, initialize=first_provisioning,
    resources=["seat:0", "seat:1", "seat:2"],
    roles={"occupant": ["launch", "use"], "auditor": ["inspect"]},
    conflicts=[["occupant", "auditor"]],
    authenticate=trusted_account, may_manage=is_host_admin, stopped=host_stopped,
)
reserved = host.grant("X", "seat:0", "occupant")["leases"][0]
assert host.available() == ["seat:1", "seat:2"]
host.grant("Y", "seat:1", "occupant", ttl_ms=3_600_000)
host.publish("/etc/ozma/account-leases-v1.json")
```

Provision once in a protected directory. Reopen with identical policy and
`initialize=False`; never recreate a missing authority automatically. Use
one database and one publisher per host. The host resolves account aliases
before `authenticate`, supplies a trusted clock and controls management.
Every conflicting pair excludes both directions across the same account's
active resources. Expiry and revocation free capacity. Other accounts can
hold those roles. Lasting author/checker restrictions remain in `RoleLeases`.

`revoke("seat:0", reserved["generation"])` compares the current grant.
An old grant cannot revoke a replacement. `fenced(reserved, "use", effect)`
checks the authenticated holder, grant, operation and lifetime under the
SQLite writer lock. The short local callback receives generation and current
revision. Do not re-enter the database, block or rely on this lock to fence
remote effects. A snapshot is a trusted host projection, never a bearer token.

`publish` atomically replaces a private file. Publish after every change and
refresh within 60 seconds for ozmad; if publication fails, withdraw the old
file and stop dependent service until reconciled. Publication and database
commit are separate. The `org.ozma.account-leases/1` snapshot contains scope
`host`, revision, `observedAt`, resource IDs, roles mapped to operation lists,
unordered conflict pairs, and active leases. Each lease names `account`,
`resource`, `role`, `generation`, `validFrom`, and mandatory `expiresAt`
(null for permanent). IDs use `[A-Za-z0-9_.:-]{1,128}`. Times, revisions and
generations are positive safe integers. A new grant uses the next revision;
unchanged grants retain their generations.
