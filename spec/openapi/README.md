# Controller HTTP API v1 (draft snapshot)

[`controller-v1.json`](controller-v1.json) is the published OpenAPI 3.1
description of the reviewed controller HTTP operations. Pin an SDK tag or
commit when generating clients. `v1` in the filename refers to the
`/api/v1` controller family; `info.version` is the controller application's
version. Publication does not mark the surface stable.

The initial subset covers health, controller JWT login, node and scenario
reads, the camera list, notifications, guest invites, and push registration
and removal. Public means published for client use; controller authentication
and scopes still apply. The FastAPI export does not describe all middleware
authorization, error responses, or the shape of untyped dictionaries. Use the
deployment's base URL and authentication configuration. In particular, this
snapshot describes the controller JWT endpoint, not the optional OIDC endpoints.
For example, with the SDK checked out at your chosen tag or commit:

```sh
npx --yes openapi-typescript@7.13.0 spec/openapi/controller-v1.json -o controller-api.ts
```

The operation list is opt-in by method and path. It excludes node registration
and telemetry, component distribution, credential and provisioning management,
the registered push-token listing, and camera detail and WHIP operations.
The legacy camera detail response can also return ingest sessions containing
relay URLs. The snapshot describes token and invite fields clients exchange;
it contains no issued tokens, configured URLs, or deployment data. Treat the
`invite_url` field in a live response as a credential: it carries the guest token.

## Provenance and regeneration

The controller's FastAPI routes and models remain the source for the generated
contract. In `ozmalabs/ozma`, `scripts/gen-controller-openapi.py` writes
`docs/openapi-controller.json`; runtime CI checks that full export for drift.
The full export is the input to this projection and still serves the runtime's
existing mobile generation path. For downstream use of the published subset,
consume this SDK artifact directly.

The projector pins the upstream commit and SHA-256, recorded in the output's
`x-ozma-source`. It retains only reviewed operations and their transitive
component schemas, omitting runtime handler and model docstrings. It does not
import or run controller code. SDK CI verifies the exact bytes projected from
the pin, then validates OpenAPI 3.1. From the SDK root:

```sh
python3 scripts/project-controller-openapi.py
python3 scripts/project-controller-openapi.py --check
python3 -m pip install openapi-spec-validator==0.7.2
python3 -m openapi_spec_validator spec/openapi/controller-v1.json
```

Pass `--source /path/to/docs/openapi-controller.json` for an offline run with
the same verified bytes. To refresh, regenerate the full export in the runtime,
run its drift check, and pin the new published runtime commit and export digest
in the projector. Review operation, parameter, default, and model changes in
the generated SDK diff before committing it. Add new operations to the list
only after reviewing their request and response contracts for publication.
