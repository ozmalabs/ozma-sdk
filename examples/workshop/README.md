# Ozma Workshop

An interactive example of [the playable workspace](../../spec/prose/profiles/terminal.md#beyond-the-terminal-a-playable-workspace-design-case).
One local session has a Three.js room, an in-world command terminal, a text
view and a separate Node CLI. The two robots give scripted answers grounded in
the selected task. They are not proxies to live coding agents. Optional voice
uses an installed local English speech voice. No model, GPU server or remote
shell is required. The browser needs WebGL 2 for the 3D scene.

## Run with Node 20+

```sh
npm ci --ignore-scripts
npm test
npm start
```

Use the private URL printed by the process. The token is a shared local pilot
capability: anyone with the URL can interact as the same operator. For a remote
machine, forward the port with `ssh -N -L 8743:127.0.0.1:8743 user@host` and
open that URL locally. Set `PORT` to use a different port. Run the printed
`WORKSHOP_TOKEN=… npm run terminal` in this directory for a separate CLI.

* Click the board or choose a task. Click Pip or Rue, or use WASD/arrows and
  **E** when close. Ask about blockers, status, scope or review.
* Click the desk monitor or press **T** with the canvas focused. The camera
  moves to the actual screen. Type `list`, `point 1`, `ask why`, `rue`.
  **Escape** or `quit` leaves the desk. `refresh` reads the current session.
* With the sample board, simulate a revision. The old selection stays pinned.
  Inspect the latest revision, then `confirm` with Rue. Switch to text mode or
  refresh the CLI to see the same receipt. Repeating confirmation for the same
  target and revision cannot enqueue another request. The review queue is local
  in memory, does not dispatch, and resets when the server stops.

## Ozagia snapshot

Export an already authorized `ozagia.portfolio.v1` graph using `ozagia portfolio
graph --manifest .ozagia/portfolio.json --json` in the bootstrap checkout. Put
the export in a private `portfolio.local.json`, then `npm start -- portfolio.local.json`.
The server reads the file on session requests; replace atomically to refresh.
Only use snapshots approved for everyone on this session. Stop the server and
start with a new token if access changes: history retains earlier references.
Duplicate task IDs are excluded; unavailable input suspends review. A snapshot
is not a live task authority. The CLI and desk accept only the same small
application command vocabulary, never system shell commands.
