# Productivity suite: measured workflows

The browser and the GTK/WebKit shell use the same layout selector. Ozma native
means the original Ozma command bar in that shell. Independent GTK controls
have a separate presenter. Layout changes do not alter document permissions,
the admitted command bindings, the selected document or the save driver.

## Contract boundary

New packages include `org.ozma.document-operations/1`. The compiler binds
command families, subjects and operations into the application revision. For
example `sum` targets `surface.sum`, whose operation is
`sum-contiguous-above-or-left` on an `empty-cell`. `append-row` is distinct
from insertion at a selection. Editing operations produce local previews;
the existing save task still owns durable content updates. Layout names, tab
positions and colors are host preferences and grant no permissions.

Python admission reconstructs both records. Rust independently reconstructs
the vocabulary for composed document surfaces. A changed subject, family,
target or operation invalidates the pair. An older pinned package can retain
its original command bar; republish it to expose the new surface operations
in menus and ribbons. No DOM lookup by caption or button position is required.

Run `PYTHONPATH=python OZMA_CHROMIUM=/path/to/chrome python3 tools/check_office_browser.py`
from the SDK checkout. The script builds a disposable package, opens it in
Chromium, drives visible controls and checks the resulting document state.
Each row is one outcome per layout. A missing button, timeout or wrong result
fails the run. The denominator is this published set of tasks, not every feature
in Microsoft 365 or Google Workspace.

| Expected outcome | Office ribbon | Google Docs-style | Ozma native |
|---|---|---|---|
| Selected text becomes bold | Home → Font → Bold | Format → Bold | Bold |
| Bold is removed | Home → Undo | Edit → Undo | Undo |
| Bold is restored | Home → Redo | Edit → Redo | Redo |
| Download contains the edited text | File → Export JSON | File → Export JSON | More → Export JSON |
| Sum of 42 and 8 displays 50 | Home → Editing → AutoSum | Insert → AutoSum | AutoSum |
| Replacing 8 with 9 updates 50 to 51 | Edit A2 | Edit A2 | Edit A2 |
| Grid gains one row at the end | Insert → + Row | Insert → + Row | + Row |
| A new slide becomes editable | Home → Slides → Add slide | Insert → Add slide | Add slide |
| Presentation displays the new title | Slide Show → Present | Slide Show → Present | Present |
| Canvas gains one rectangle | Insert → Rectangle | Insert → Rectangle | Rectangle |

The test also checks switching without remounting Writer, retention of text,
preference after reload, narrow-screen overflow, Ctrl+F1 ribbon collapse and
expand, and Alt+/ command search followed by an actual download. The native
baseline also covers offline recovery, version conflicts, cycles and SVG export.

## Reference behavior and gaps

* [Word Home and Font](https://support.microsoft.com/en-us/word/word-for-new-users)
  and [Word shortcuts](https://support.microsoft.com/en-us/accessibility/word/keyboard-shortcuts-in-word):
  compare selection formatting and ribbon collapse. Full styles, KeyTips,
  tracked changes and DOCX round trips remain outside this check.
* [Excel basic tasks](https://support.microsoft.com/en-us/excel/basic-tasks-in-excel)
  and [Google Sheets SUM](https://support.google.com/docs/answer/3093669?hl=en):
  Ozma fills an empty cell using the contiguous range above, otherwise to
  the left. Adding a row appends it. Insertion at a chosen index with reference
  rewriting, pivot tables and XLSX round trips are separate gaps.
* [PowerPoint basic tasks](https://support.microsoft.com/en-us/powerpoint/basic-tasks-for-creating-a-powerpoint-presentation)
  and [Google Slides presentation](https://support.google.com/docs/answer/1696787?hl=en):
  compare creating and presenting slides. Master layouts, presenter notes and
  PPTX round trips are not covered.
* [Google Docs shortcuts](https://support.google.com/docs/answer/179738?hl=en):
  compare editing menus and Alt+/ tool search. Search covers available menu
  commands. Suggesting mode, threaded comments and shared revision history
  are separate work. JSON export and Canvas are Ozma-specific checks.

These are documented reference workflows. The automated run exercises Ozma;
it does not log in to the reference products or compare their screenshots.
