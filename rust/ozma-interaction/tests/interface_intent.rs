// SPDX-License-Identifier: MIT
use ozma_interaction::interface_intent::{
    resolve_candidates, verify, Binding, Outcome, Verdict, Witness,
};
use serde_json::Value;
use std::collections::BTreeMap;

fn fixture() -> Value {
    serde_json::from_str(include_str!(
        "../../../conformance/golden/interface-intent-i0.json"
    ))
    .unwrap()
}

fn witnesses() -> BTreeMap<(String, String), Witness> {
    [
        (
            "reachable",
            "activate-studio",
            serde_json::json!({"actions": 0}),
        ),
        (
            "feedback-confirmed",
            "activate-studio",
            serde_json::json!({"source": "owner-receipt", "deadline_ms": 5000}),
        ),
    ]
    .into_iter()
    .map(|(name, subject, arguments)| {
        (
            (name.to_owned(), subject.to_owned()),
            Witness {
                outcome: Outcome::Satisfied,
                arguments,
            },
        )
    })
    .collect()
}

fn bindings(generation: u64, split: bool, writers: usize) -> Vec<Binding> {
    vec![
        Binding {
            subject: "selected-studio".into(),
            surface: "surface-b".into(),
            generation,
            writer: writers > 0,
        },
        Binding {
            subject: "activate-studio".into(),
            surface: if split { "surface-other" } else { "surface-b" }.into(),
            generation,
            writer: writers > 1,
        },
    ]
}

#[test]
fn missing_or_ambiguous_mandatory_bindings_are_not_admitted() {
    let mut f = fixture();
    let mut snapshot = f["host_snapshot"].clone();
    snapshot["selected"]["enabled"] = serde_json::json!(true);
    assert_eq!(
        verify(&f["intent"], &snapshot, &witnesses(), vec![], 128).verdict,
        Verdict::Unknown
    );
    let mut duplicate = bindings(1, false, 1);
    duplicate.push(duplicate[0].clone());
    assert_eq!(
        verify(&f["intent"], &snapshot, &witnesses(), duplicate, 128).verdict,
        Verdict::Conflict
    );
}

#[test]
fn unimplemented_group_semantics_are_not_admitted() {
    let mut f = fixture();
    let mut snapshot = f["host_snapshot"].clone();
    snapshot["selected"]["enabled"] = serde_json::json!(true);
    f["intent"]["groups"][0]["relations"] = serde_json::json!(["mirroring"]);
    assert_eq!(
        verify(
            &f["intent"],
            &snapshot,
            &witnesses(),
            bindings(1, false, 1),
            128
        )
        .verdict,
        Verdict::Unknown
    );
}

#[test]
fn incompatible_profile_and_unavailable_surface_refuse() {
    let f = fixture();
    let mut snapshot = f["host_snapshot"].clone();
    snapshot["selected"]["enabled"] = serde_json::json!(true);
    let mut intent = f["intent"].clone();
    intent["profile_revision"] = serde_json::json!("future-draft");
    assert_eq!(
        verify(&intent, &snapshot, &witnesses(), bindings(1, false, 1), 128).verdict,
        Verdict::Refused
    );
    let mut snapshot = snapshot;
    snapshot["topology"][0]["availability"] = serde_json::json!("unavailable");
    assert_eq!(
        verify(
            &f["intent"],
            &snapshot,
            &witnesses(),
            bindings(1, false, 1),
            128
        )
        .verdict,
        Verdict::Refused
    );
}

#[test]
fn duplicate_and_dangling_intent_references_refuse() {
    let mut f = fixture();
    let snapshot = {
        let mut s = f["host_snapshot"].clone();
        s["selected"]["enabled"] = serde_json::json!(true);
        s
    };
    f["intent"]["rules"][0]["subjects"] = serde_json::json!(["missing-subject"]);
    assert_eq!(
        verify(
            &f["intent"],
            &snapshot,
            &witnesses(),
            bindings(1, false, 1),
            128
        )
        .verdict,
        Verdict::Refused
    );
    let mut f = fixture();
    f["intent"]["content"].as_array_mut().unwrap()[1]["id"] = serde_json::json!("selected-studio");
    assert_eq!(
        verify(
            &f["intent"],
            &snapshot,
            &witnesses(),
            bindings(1, false, 1),
            128
        )
        .verdict,
        Verdict::Refused
    );
}

#[test]
fn candidate_resolution_is_stable_and_skips_inadmissible_plans() {
    let f = fixture();
    let mut snapshot = f["host_snapshot"].clone();
    snapshot["selected"]["enabled"] = serde_json::json!(true);
    let good = bindings(1, false, 1);
    let split = bindings(1, true, 1);
    let forward = resolve_candidates(
        &f["intent"],
        &snapshot,
        &witnesses(),
        vec![split.clone(), good.clone()],
        128,
    );
    let reverse = resolve_candidates(
        &f["intent"],
        &snapshot,
        &witnesses(),
        vec![good.clone(), split],
        128,
    );
    assert_eq!(forward.result.verdict, Verdict::Admitted);
    assert_eq!(reverse.result.verdict, Verdict::Admitted);
    assert_eq!(forward.selected_index, Some(1));
    assert_eq!(reverse.selected_index, Some(0));
    assert_eq!(forward.result.bindings, reverse.result.bindings);
    let limited = resolve_candidates(
        &f["intent"],
        &snapshot,
        &witnesses(),
        vec![good.clone(), bindings(1, true, 1)],
        1,
    );
    assert_eq!(limited.selected_index, None);
    assert_eq!(limited.result.verdict, Verdict::BudgetExhausted);
    let none = resolve_candidates(
        &f["intent"],
        &snapshot,
        &witnesses(),
        vec![bindings(1, true, 1)],
        128,
    );
    assert_eq!(none.selected_index, None);
    assert_eq!(none.result.verdict, Verdict::Conflict);
}

#[test]
fn shared_pilot_must_guard_and_group_admit() {
    let f = fixture();
    let mut snapshot = f["host_snapshot"].clone();
    snapshot["selected"]["enabled"] = serde_json::json!(true);
    let result = verify(
        &f["intent"],
        &snapshot,
        &witnesses(),
        bindings(1, false, 1),
        128,
    );
    assert_eq!(result.verdict, Verdict::Admitted);
    assert_eq!(result.rules.len(), 1);
    assert_eq!(result.rules[0].outcome, Outcome::Satisfied);
}

#[test]
fn split_writers_stale_generation_and_unknown_fail_closed() {
    let f = fixture();
    let mut snapshot = f["host_snapshot"].clone();
    snapshot["selected"]["enabled"] = serde_json::json!(true);
    assert_eq!(
        verify(
            &f["intent"],
            &snapshot,
            &witnesses(),
            bindings(1, true, 1),
            128
        )
        .verdict,
        Verdict::Conflict
    );
    assert_eq!(
        verify(
            &f["intent"],
            &snapshot,
            &witnesses(),
            bindings(2, false, 1),
            128
        )
        .verdict,
        Verdict::Refused
    );
    let missing = BTreeMap::new();
    assert_eq!(
        verify(
            &f["intent"],
            &snapshot,
            &missing,
            bindings(1, false, 1),
            128
        )
        .verdict,
        Verdict::Unknown
    );
    let mut wrong_arguments = witnesses();
    wrong_arguments
        .get_mut(&("reachable".into(), "activate-studio".into()))
        .unwrap()
        .arguments = serde_json::json!({"actions": 1});
    assert_eq!(
        verify(
            &f["intent"],
            &snapshot,
            &wrong_arguments,
            bindings(1, false, 1),
            128
        )
        .verdict,
        Verdict::Unknown
    );
    assert_eq!(
        verify(
            &f["intent"],
            &f["host_snapshot"],
            &witnesses(),
            bindings(1, false, 1),
            0
        )
        .verdict,
        Verdict::BudgetExhausted
    );
}

#[test]
fn must_condition_false_refuses_and_unknown_condition_is_not_admitted() {
    let f = fixture();
    let mut snapshot = f["host_snapshot"].clone();
    snapshot["selected"]["enabled"] = serde_json::json!(false);
    assert_eq!(
        verify(
            &f["intent"],
            &snapshot,
            &witnesses(),
            bindings(1, false, 1),
            128
        )
        .verdict,
        Verdict::Admitted
    );
    snapshot.as_object_mut().unwrap().remove("selected");
    assert_eq!(
        verify(
            &f["intent"],
            &snapshot,
            &witnesses(),
            bindings(1, false, 1),
            128
        )
        .verdict,
        Verdict::Unknown
    );
    snapshot
        .as_object_mut()
        .unwrap()
        .insert("selected".into(), serde_json::json!({"enabled": true}));
    let violated: BTreeMap<_, _> = [(
        "reachable".into(),
        "activate-studio".into(),
        Witness {
            outcome: Outcome::Violated,
            arguments: serde_json::json!({"actions": 0}),
        },
    )]
    .into_iter()
    .map(|(n, s, w)| ((n, s), w))
    .collect();
    assert_eq!(
        verify(
            &f["intent"],
            &snapshot,
            &violated,
            bindings(1, false, 1),
            128
        )
        .verdict,
        Verdict::Conflict
    );
}

#[test]
fn writer_exclusivity_rejects_zero_or_multiple_writers() {
    let f = fixture();
    let mut snapshot = f["host_snapshot"].clone();
    snapshot["selected"]["enabled"] = serde_json::json!(true);
    assert_eq!(
        verify(
            &f["intent"],
            &snapshot,
            &witnesses(),
            bindings(1, false, 0),
            128
        )
        .verdict,
        Verdict::Admitted
    );
    let mut two_writers = bindings(1, false, 1);
    two_writers[1].writer = true;
    assert_eq!(
        verify(&f["intent"], &snapshot, &witnesses(), two_writers, 128).verdict,
        Verdict::Conflict
    );
}
