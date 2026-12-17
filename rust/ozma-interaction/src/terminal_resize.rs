// SPDX-License-Identifier: MIT
//! Presentation-local resize policy. No transport, parser, grant or PTY ownership.
//! Call on a single event loop with monotonic milliseconds. Feed only positive
//! cell dimensions, never zero-size minimize events. See terminal-resize.md.

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Grid {
    cols: u16,
    rows: u16,
}

impl Grid {
    pub fn new(cols: u16, rows: u16) -> Option<Self> {
        (cols > 0 && rows > 0).then_some(Self { cols, rows })
    }

    pub fn cells(self) -> (u16, u16) {
        (self.cols, self.rows)
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Mode {
    /// Existing PTY, resize permitted and presentation selected by session policy.
    LegacyOwner,
    /// Fixed grid, observer, other owner, or detected cell/video source.
    ViewOnly,
    /// Re-layout semantic content locally. No PTY resize, even on drag end.
    Native,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Request {
    pub generation: u64,
    pub sequence: u64,
    pub grid: Grid,
}

#[derive(Debug)]
pub struct Resize {
    mode: Mode,
    generation: u64,
    sequence: u64,
    viewport: Grid,
    applied: Grid,
    dirty_since: Option<u64>,
    changed_at: u64,
    pending: Option<Request>,
}

impl Resize {
    pub fn new(mode: Mode, generation: u64, grid: Grid) -> Self {
        Self {
            mode,
            generation,
            sequence: 0,
            viewport: grid,
            applied: grid,
            dirty_since: None,
            changed_at: 0,
            pending: None,
        }
    }

    /// Returns true for an immediate local layout change. Does not send input.
    pub fn change(&mut self, now: u64, grid: Grid) -> bool {
        if self.viewport == grid {
            return false;
        }
        self.viewport = grid;
        if self.mode == Mode::LegacyOwner {
            self.changed_at = now;
            if self.pending.map_or(self.applied, |p| p.grid) == grid {
                self.dirty_since = None;
            } else {
                self.dirty_since.get_or_insert(now);
            }
        }
        true
    }

    pub fn viewport(&self) -> Grid {
        self.viewport
    }

    /// Repropose unchanged local dimensions after an explicit ownership transfer.
    pub fn propose_current(&mut self, now: u64) {
        if self.mode == Mode::LegacyOwner
            && self.pending.map_or(self.applied, |p| p.grid) != self.viewport
        {
            self.changed_at = now;
            self.dirty_since.get_or_insert(now);
        }
    }

    /// The caller schedules this deadline even if no more resize events arrive.
    pub fn deadline(&self) -> Option<u64> {
        if self.pending.is_some() {
            return None;
        }
        self.dirty_since.map(|start| {
            self.changed_at
                .saturating_add(100)
                .min(start.saturating_add(300))
        })
    }

    /// At most one outstanding request. A settled drag bypasses the quiet timer.
    pub fn take(&mut self, now: u64, settled: bool) -> Option<Request> {
        if !settled && now < self.deadline()? {
            return None;
        }
        if self.pending.is_some() || self.mode != Mode::LegacyOwner {
            return None;
        }
        self.dirty_since?;
        self.sequence = self.sequence.checked_add(1)?;
        let request = Request {
            generation: self.generation,
            sequence: self.sequence,
            grid: self.viewport,
        };
        self.pending = Some(request);
        self.dirty_since = None;
        Some(request)
    }

    /// Use only on confirmation of this exact size. For an unacknowledged legacy
    /// transport, completion is local ordered submission, NOT remote frame proof.
    pub fn complete(&mut self, request: Request) -> bool {
        if self.pending != Some(request) {
            return false;
        }
        self.pending = None;
        self.applied = request.grid;
        true
    }

    /// Fresh authority or binding snapshot. Never replay an old drag on transfer.
    /// The host can explicitly propose the viewport again if still authorized.
    pub fn rebind(&mut self, mode: Mode, generation: u64, grid: Grid) -> bool {
        if generation <= self.generation {
            return false;
        }
        let viewport = self.viewport;
        *self = Self::new(mode, generation, grid);
        self.viewport = viewport;
        true
    }
}

/// Renderer-side mailbox of *complete*, immutable scenes. The scene must include
/// the cell grid, cursor, selection, overlays and geometry for a single revision.
/// Sequence numbers are assigned before asynchronous rendering starts.
pub struct FrameLatch<T> {
    epoch: u64,
    newest: Option<u64>,
    queued: Option<T>,
    displayed: Option<T>,
}

impl<T> FrameLatch<T> {
    pub fn new(epoch: u64) -> Self {
        Self {
            epoch,
            newest: None,
            queued: None,
            displayed: None,
        }
    }

    /// A local surface change invalidates unfinished work, not the visible scene.
    pub fn resize(&mut self, epoch: u64) -> bool {
        if epoch <= self.epoch {
            return false;
        }
        self.epoch = epoch;
        self.newest = None;
        self.queued = None;
        true
    }

    /// Never enqueue raw VT fragments, relative diffs or unready GPU buffers.
    pub fn ready(&mut self, epoch: u64, seq: u64, scene: T) -> bool {
        if epoch != self.epoch || self.newest.is_some_and(|n| seq <= n) {
            return false;
        }
        self.newest = Some(seq);
        self.queued = Some(scene);
        true
    }

    /// Call once per compositor frame opportunity. False means reuse the
    /// previous scene, clipped/padded locally if the drawable changed size.
    pub fn on_frame(&mut self) -> (bool, Option<&T>) {
        let next = self.queued.take();
        let changed = next.is_some();
        if changed {
            self.displayed = next;
        }
        (changed, self.displayed.as_ref())
    }

    /// Revoke or switch sessions before presenting any more content.
    pub fn invalidate(&mut self, epoch: u64) -> bool {
        if !self.resize(epoch) {
            return false;
        }
        self.displayed = None;
        true
    }
}
