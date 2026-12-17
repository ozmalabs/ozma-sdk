// SPDX-License-Identifier: MIT
use ozma_interaction::terminal_resize::{FrameLatch, Grid, Mode, Resize};

#[test]
fn frame_pacing_discards_superseded_scenes_not_the_displayed_frame() {
    let mut latch = FrameLatch::new(1);
    latch.ready(1, 0, "old");
    assert_eq!(latch.on_frame(), (true, Some(&"old")));
    latch.ready(1, 1, "old-size repaint");
    latch.resize(2);
    assert_eq!(latch.on_frame(), (false, Some(&"old")));
    assert!(!latch.ready(1, 2, "late old size"));
    assert!(latch.ready(2, 2, "new"));
    assert!(latch.ready(2, 4, "newest"));
    assert!(!latch.ready(2, 3, "late"));
    assert_eq!(latch.on_frame(), (true, Some(&"newest")));
    assert_eq!(latch.on_frame(), (false, Some(&"newest")));
    latch.ready(2, 5, "private");
    assert!(latch.invalidate(3));
    assert!(!latch.ready(2, 6, "private"));
    assert_eq!(latch.on_frame(), (false, None));
}

fn grid(cols: u16) -> Grid {
    Grid::new(cols, 86).unwrap()
}

#[test]
fn drag_with_delayed_completion_converges_without_a_backlog() {
    let mut view = Resize::new(Mode::LegacyOwner, 1, grid(338));
    let mut sent = Vec::new();
    for t in 0..166u16 {
        assert!(view.change(t as u64 * 5, grid(337 - t)));
        if let Some(r) = view.take(t as u64 * 5, false) {
            sent.push(r);
        }
    }
    assert_eq!(sent.len(), 1);
    assert_eq!(view.viewport(), grid(172));
    assert!(view.complete(sent[0]));
    let last = view.take(825, true).unwrap();
    assert_eq!(last.grid, grid(172));
    assert!(!view.complete(sent[0]));
    assert!(view.complete(last));
    assert_eq!(view.deadline(), None);
}

#[test]
fn quiet_timer_and_round_trip_to_initial_size() {
    let mut view = Resize::new(Mode::LegacyOwner, 1, grid(338));
    assert!(Grid::new(0, 0).is_none());
    view.change(0, grid(337));
    assert!(!view.change(99, grid(337)));
    assert!(view.take(99, false).is_none());
    let first = view.take(100, false).unwrap();
    view.change(120, grid(338));
    assert!(view.complete(first));
    assert_eq!(view.take(220, false).unwrap().grid, grid(338));
}

#[test]
fn ownership_change_cancels_drag_and_fences_late_completion() {
    let mut view = Resize::new(Mode::LegacyOwner, 1, grid(338));
    view.change(0, grid(172));
    let first = view.take(1, true).unwrap();
    view.change(2, grid(173));
    assert!(view.rebind(Mode::ViewOnly, 2, grid(95)));
    assert!(!view.rebind(Mode::LegacyOwner, 1, grid(338)));
    assert!(!view.complete(first));
    assert!(view.take(500, true).is_none());
    assert_eq!(view.viewport(), grid(173));
    assert!(view.rebind(Mode::LegacyOwner, 3, grid(95)));
    view.propose_current(600);
    assert_eq!(view.take(601, true).unwrap().grid, grid(173));
}

#[test]
fn native_and_observing_views_resize_independently() {
    for mode in [Mode::Native, Mode::ViewOnly] {
        let mut a = Resize::new(mode, 1, grid(338));
        let b = Resize::new(mode, 1, grid(172));
        a.change(1, Grid::new(95, 51).unwrap());
        assert_eq!(a.viewport().cells(), (95, 51));
        assert_eq!(b.viewport(), grid(172));
        assert_eq!(a.deadline(), None);
        assert!(a.take(500, true).is_none());
    }
}
