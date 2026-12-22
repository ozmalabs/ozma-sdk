# Office editors

The integrated delivery SDK provides Writer, Sheets, Slides, and Canvas as browser-based editors. Qualification requires Playwright and its Chromium shell installed locally (the harness does not download a browser). From the repository root:

```sh
PYTHONPATH=python OZMA_CHROMIUM="$HOME/.cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux64/chrome-headless-shell" /usr/bin/python3 tools/check_office_browser.py
```

The harness creates a temporary Host, bundles `examples/delivery/office.ozro`, admits Alice with all four app capabilities, and uses Chromium against that Host. It checks editing and saved state after reload, sheet arithmetic/range references and cycle reporting, slide presentation, canvas rectangle persistence and SVG download/XML parsing, and uncaught browser errors.

## Local delivery recipe

Run from the repository root. This initializes a Host, bundles the example manifest into an image, extracts the returned image pin, admits Alice to all four apps in one command, starts the server, then opens the login page. Keep the serving process running in its terminal; use the printed host URL and Alice's credentials in `HOST/accounts.json` at `/login`.

```sh
set -eu
HOST=/tmp/ozma-office-host
IMAGE=/tmp/ozma-office-image.ozro
PYTHONPATH=python python3 -m ozma_sdk.delivery init "$HOST"
BUNDLE=$(PYTHONPATH=python python3 -m ozma_sdk.delivery bundle "$IMAGE" examples/delivery/office.json)
PIN=$(printf '%s\n' "$BUNDLE" | python3 -c 'import json,sys; print(json.load(sys.stdin)["pin"])')
PYTHONPATH=python python3 -m ozma_sdk.delivery admit "$HOST" "$IMAGE" --pin "$PIN" \
  --app writer --app sheets --app slides --app canvas \
  --user alice --capability writer --capability sheets --capability slides --capability canvas
PYTHONPATH=python python3 -m ozma_sdk.delivery serve "$HOST" --port 8080
```

Visit `http://127.0.0.1:8080/login`. For bundle, the image is the output path; `bundle IMAGE MANIFEST` prints JSON containing the pin, and `admit ROOT IMAGE --pin PIN` accepts repeated `--app`, `--user`, and `--capability` options. See `examples/delivery/office.json` for the manifest shape: an array of entries with `id`, `kind`, `title`, `files`, and `widgets`.

## Editors and state

Use the document title to switch between documents. **New** creates another document in the same app. **More** contains import, rename, downloads and deletion; press Escape to dismiss it. Save with **Save** or Ctrl+S (Command+S on Mac) while focused in the editor. Switching documents retains edits in memory and resets undo history. On small screens, scroll the app strip or editing tools sideways to reach additional commands.

Writer is a lightweight text editor; it imports plain text/Markdown and exports basic Markdown or JSON. Sheets supports cell editing and a limited formula subset, with CSV import/export. Treat CSV from untrusted sources cautiously: spreadsheet programs may interpret formula-like cells when opening exported data. Slides provides basic slide editing and presentation. Canvas is a simple drawing editor inspired by the Studio canvas, with SVG export for supported objects. Browser Print is an unmanaged browser feature, not a managed document export; see [printing](profiles/printing.md).

Each app's state is JSON with a `files` array of `{name,data}` documents. The single-principal state limit is 1 MiB per app, including JSON serialization overhead. Changes are not persisted until you explicitly choose **Save**; saving applies across the app's files. Export each modified file before reloading so you retain a recovery copy if concurrent changes cause a conflict.

These are deliberately lightweight editors, not full desktop Office compatibility: there is no DOCX/XLSX/PPTX support or complete formula, animation, or vector-graphics coverage. Sheet formulas support only the implemented subset, and SVG export does not represent arbitrary external artwork. Browser qualification demonstrates only the workflows it exercises.
