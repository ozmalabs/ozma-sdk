# Ozagia workspace

Ozagia is an SDK-native browser workspace delivered through the same delivery flow as Office. It gives an authenticated user a browser interface to an Ozagia console service; it does not make Ozagia itself part of the browser or expose the console credential to browser code. The browser test requires Writer to be admitted as well; see [Office](office.md).

## Deliver and serve

Build and admit the application using the SDK delivery CLI:

```sh
PYTHONPATH=python python3 -m ozma_sdk.delivery init HOST
PYTHONPATH=python python3 -m ozma_sdk.delivery bundle IMAGE examples/delivery/ozagia.json
PYTHONPATH=python python3 -m ozma_sdk.delivery admit HOST IMAGE --pin PIN --app ozagia --user alice --capability ozagia
```

Configure the server with a private JSON file, for example:

```json
{"alice":{"port":18764,"token":"REPLACE","execute":false}}
```

Then serve the host with that configuration:

```sh
PYTHONPATH=python python3 -m ozma_sdk.delivery serve HOST --ozagia-config PRIVATE.json --port 18765
```

`PRIVATE.json` contains upstream credentials and policy. Keep it outside served data and restrict it to its owner (for example, mode `0600`). Never check real tokens into source control or publish this file. The example token is a placeholder.

For each principal, the operator runs one trusted, loopback-only upstream console, configured with that principal's project root and token. For Alice, the upstream command is:

```sh
ozagia console --root PROJECT --port 18764 --token TOKEN --agent-service SOCKET
```

The port and token in the private configuration must match the upstream console. Bind the console only to loopback and protect its socket and project files. Do not expose the upstream console directly to browsers or untrusted networks. The delivery server mediates access and applies the principal's configured policy; it must not treat a browser-supplied identity or capability as authorization.

## Scope, permissions, and risks

The Ozagia capability grants the user access to this workspace through the authenticated delivery host. The server maps the authenticated principal to that principal's upstream port, token, and execution policy. Give the capability only to intended users. A compromised delivery host, private configuration, upstream process, or project can expose credentials or permit actions with the upstream process's authority. Keep services patched, use trusted project roots and agent-service sockets, and limit filesystem and network permissions of the upstream process.

The browser must never receive or persist the upstream token. It should communicate only through the authenticated delivery host. Avoid placing secrets in URLs, logs, error messages, or client-visible configuration.

Preview and execution are distinct. Preview requests inspect or prepare a task and return a preview response; they must not be represented as a completed run. With `"execute": false`, run submission is disabled and the server must reject execution even if a client attempts to bypass the UI. Enable execution only for principals and projects that are explicitly trusted to run tasks, and only after reviewing the upstream service's authority and the consequences of the task. A preview is not a guarantee that execution is safe or side-effect-free in every upstream implementation; treat preview output and project content as potentially sensitive or untrusted.
