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

### Edition 2 measurements

The same browser test now checks these additional results in every layout.
Count one outcome per numbered item. The ten baseline outcomes plus these
twenty give 30 per layout, 90 across all three. These are functional checks
against a selected vocabulary. They do not measure market-wide feature parity.

| Editor | Additional outcomes | Entry points |
|---|---|---|
| Writer | 1 underline selection, 2 strike selection, 3 clear formatting, 4 numbered list | Home / Format / editing tools |
| Writer review | 5 comment on selected text, 6 resolve it, 7 reopen comments after reload, 8 save a named version, 9 restore its content after an intervening edit and reload | Review and History / editing tools |
| Sheets | 10 average = 25.5, 11 minimum = 9, 12 maximum = 42, 13 numeric count = 2 for 42 and 9 | Home / Insert / spreadsheet tools |
| Slides | 14 duplicate with independent title, 15 move earlier, 16 move later, 17 decline deletion without losing the duplicate, 18 confirm deletion while preserving the original | Slide / slide tools |
| Canvas | 19 duplicate a selected shape, 20 move the selected copy to the back and back to the front | Arrange / shape tools |

Edition 2 extends the original `org.ozma.document-operations/1` profile.
`resolve-comment` and `restore-version` take an integer object ID. Opening a
panel and acting on a specific entry are separate operations. Restore and
slide deletion require confirmation. Local review changes use the same save,
undo and recovery path as document edits. Reverting content keeps review
metadata. The original and edition 1 packages retain their admitted vocabulary.

Comments retain a literal quote, not a live range after subsequent edits.
Review data travels with the document, including JSON exports. Anyone with
document read access can see it. There is no separate reviewer identity or
live shared thread. Limits are 256 comments, ten named run snapshots and
256 KiB of UTF-8 review JSON. Snapshots are user-created, not an audit log.
The aggregate buttons use a contiguous range above or to the left of an empty
cell. Arbitrary multi-range selection and full spreadsheet compatibility
remain open. The independent GTK presenter does not implement this full set.

Run `node tools/check_review.cjs` for the headless review reducer and
`PYTHONPATH=python python3 -m pytest -q conformance/suites/python/test_document_operations.py`
for revision, operation, confirmation and downgrade rejection tests.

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
