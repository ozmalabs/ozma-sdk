# Terminal presentation during live resize — draft pilot

The primary requirement is a visually continuous drag: no exposed clear frame,
split repaint, stale cursor on new text or catch-up animation. The secondary
requirement is convergence to the right terminal size. A client must be able
to paint even when a remote application is stalled. Neither requirement depends
on enabling a feature in the remote program, VPN or multiplexer.

## Two independent clocks

**Local presentation.** At each compositor frame opportunity take the latest
drawable size, scale and damage. Resize the backing surface outside network I/O.
Retain a drawable copy of the last authorized scene independently of swapchain
images. While rebuilding, composite that copy at the new extent, anchored and
clipped or padded with the terminal background. Do not clear to the front buffer,
stretch glyphs on each event, or expose an uninitialized border. Retain old GPU
resources until their fences retire. Use synchronized compositor presentation
(e.g. FIFO where supported), not immediate swaps or a timer assuming 60 Hz.
On monitor/scale change refresh the frame source and glyph metrics. On minimize
suspend acquisition, not input parsing. On access loss blank immediately and
invalidate cached scenes, including any queued for presentation.

**Remote geometry.** Only a permitted size owner requests changes to the one
PTY grid. Coalesce equal cell sizes and intermediate drags; submit the final
size promptly. Schedule the quiet deadline even without another event. Never
block presentation on a round trip. The pilot starts at 100 ms quiet / 300 ms
maximum continuous-drag interval when no request is outstanding. On a lost or
refused request reconcile with the authoritative size and generation; never
mistake a socket write for an acknowledged remote repaint. A tmux session may
select a different active client. Respect its actual policy. Suppress feedback
loops from size notifications. Local resizing never grants input or ownership.

## Coherent output is separate from display VSync

For an unmodified VT application, parse **every** byte in order, including
partial escape sequences and UTF-8, updating a retained grid offscreen. Never
drop byte deltas. Publish self-contained scenes, not socket reads. Honor
synchronized output (DEC private mode 2026) when available, with bounded
timeout and disconnect recovery. Without markers there is no reliable end of
repaint: batch damage to frame boundaries, briefly retain the previous scene
across clear/repaint bursts, and bound the hold so a slow link cannot freeze
the screen. Never hide a revocation behind this heuristic. Preserve logical
scroll anchors for known wrapped history; preserve absolute cells for full-screen
TUIs. Do not send pointer input mapped against obsolete geometry.

For a detected grid (including the controller OCR bridge), buffer geometry,
grid and cursor as one revision. Never write a detected display size back to
the source as a resize request. Missing delta bases require resynchronization.
Where Ozma itself emits VT to an outer terminal, bracket complete redraws
only when synchronized output is supported end to end. Ozma cannot control
another renderer's swap interval or repair physical scanout tearing upstream.

For native Ozma surfaces, send revisioned semantic changes and stable anchors.
Each presentation reflows independently from a local snapshot, including draft,
selection, scroll position and cursor. One view's resize must require zero remote
layout round trips and must not move another view. Use the same scene boundary
for terminal, chrome, overlays and input hit-testing. Native snapshots replace
heuristic repaint detection, not the need for synchronized display presentation.

## Evidence still needed

Compare immediate paint and bounded hold on the same delayed stream. Inject
a warning during resize and a final update after the last geometry request.
Check reading position, time to the warning, its availability to assistive
output, stale-input refusal and final convergence for each viewer. A frozen
frame can score zero blanks. Count interrupted redraws before correction and
report the cost of holding frames alongside the reader benefit. See the
[core criteria](../core/reference.md#well-formedness-across-profiles).

`rust/ozma-interaction/src/terminal_resize.rs` provides the policy and scene
mailbox, not a GPU renderer. Exercise the same TUI locally, through tmux, then
through the VPN with three different client sizes. Inject delay, uneven chunking,
late completions and scale changes. Compare an unmodified VT app, synchronized
VT and native rendering. Record frame intervals, stale/blank/mixed frames,
input-to-present latency, resize request count and time to final correct grid.
Use compositor presentation feedback and high-speed capture for physical tearing;
a screenshot or a passing state-machine test cannot establish tear-free scanout.
