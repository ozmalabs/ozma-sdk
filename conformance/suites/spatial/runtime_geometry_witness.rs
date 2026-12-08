// SPDX-License-Identifier: MIT
//! Optional fixture producer. Run as an ozma-node Cargo example at de5b3581e.

use ozma_node::display_driver_ir::{try_resolve_frame_origin_mm, WorldFrameEdge};
use serde_json::{json, Value};

fn placement(arm_offset_mm: [f64; 3]) -> [f64; 3] {
    let data = json!([
        {
            "id": "mount", "parent_frame_id": "desk", "child_frame_id": "mount",
            "child_kind": "object", "translation_mm": [15.0, -4.0, 10.0],
            "rotation_deg": [0.0, 0.0, 90.0]
        },
        {
            "id": "arm", "parent_frame_id": "mount", "child_frame_id": "arm",
            "child_kind": "object", "translation_mm": arm_offset_mm,
            "rotation_deg": [90.0, 0.0, 0.0]
        },
        {
            "id": "midair", "parent_frame_id": "arm", "child_frame_id": "midair",
            "child_kind": "object", "translation_mm": [0.0, 2.5, 0.0]
        }
    ]);
    let edges: Vec<WorldFrameEdge> = serde_json::from_value(data).unwrap();
    try_resolve_frame_origin_mm(&edges, "midair").unwrap()
}

fn main() {
    // The fixture declares desk as its root. The runtime resolver alone does not
    // establish that the desk is authorized or that a missing parent is a root.
    let placements: Value = json!({
        "placement-1": placement([2.0, 0.0, 0.0]),
        "placement-2": placement([2.0, 0.0, -5.0]),
    });
    println!("{placements}");
}
