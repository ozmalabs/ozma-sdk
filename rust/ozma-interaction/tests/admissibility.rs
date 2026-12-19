// SPDX-License-Identifier: MIT
use ozma_interaction::admissibility::*;

fn camera() -> Projection {
    serde_json::from_str(include_str!(
        "../../../conformance/golden/admissibility-camera.json"
    ))
    .unwrap()
}
fn add(p: &mut Projection, name: &str) {
    p.facts.push(Fact {
        id: name.into(),
        context: p.context.clone(),
        source: "fixture".into(),
        observed_ms: 90,
        expires_ms: 150,
        evidence: Evidence::Verified,
    });
}
fn ready() -> Projection {
    let mut p = camera();
    for name in [
        "selected",
        "probe.allowed",
        "compatible",
        "confirmed",
        "view.grant",
        "capacity",
        "input.preserved",
    ] {
        add(&mut p, name);
    }
    p
}
fn steps(p: &Projection) -> Vec<String> {
    let result = p.resolve().unwrap();
    assert!(!result.dispatch_authorized);
    result.steps.into_iter().map(|s| s.task).collect()
}

#[test]
fn selection_confirmation_attempt_and_effect_are_distinct() {
    let mut p = camera();
    add(&mut p, "probe.allowed");
    assert_eq!(steps(&p), ["select.camera"]);
    add(&mut p, "selected");
    assert_eq!(steps(&p), ["probe.sink"]);
    add(&mut p, "compatible");
    assert_eq!(steps(&p), ["confirm.route"]);
    add(&mut p, "confirmed");
    assert!(steps(&p).is_empty());
    let mut p = ready();
    assert_eq!(steps(&p), ["activate.route"]);
    assert_eq!(p.resolve().unwrap().steps[0].valid_until_ms, Some(150));
    p.attempted.push("route.accepted".into());
    assert_eq!(
        p.resolve().unwrap().residuals["route.accepted"],
        Reason::Reconcile
    );
    assert!(steps(&p).is_empty());
    add(&mut p, "route.accepted");
    assert_eq!(steps(&p), ["observe.render"]);
    assert!(!p.resolve().unwrap().satisfied);
    add(&mut p, "picture.visible");
    assert!(p.resolve().unwrap().satisfied);
    assert!(steps(&p).is_empty());
    p.now_ms = 150;
    assert!(steps(&p).is_empty());
    assert!(!p.resolve().unwrap().satisfied);
}

#[test]
fn all_context_dimensions_and_time_are_binding() {
    for field in [
        "actor",
        "scope",
        "subject",
        "incarnation",
        "intent_revision",
        "occurrence",
        "snapshot",
    ] {
        let mut p = ready();
        let mut context = serde_json::to_value(&p.context).unwrap();
        context[field] = "other".into();
        p.facts[4].context = serde_json::from_value(context).unwrap();
        assert!(steps(&p).is_empty());
        let mut absent = ready();
        absent.facts.remove(4);
        assert_eq!(p.resolve(), absent.resolve());
    }
    let mut p = ready();
    p.facts[4].expires_ms = 100;
    assert_eq!(p.resolve().unwrap().residuals["view.grant"], Reason::Stale);
    p.facts[4].expires_ms = 150;
    p.facts[4].observed_ms = 101;
    assert_eq!(
        p.resolve().unwrap().residuals["view.grant"],
        Reason::Unknown
    );
    p.facts[4].observed_ms = 90;
    p.facts[4].evidence = Evidence::Denied;
    assert!(steps(&p).is_empty());
    p.facts[4].evidence = Evidence::Absent;
    assert_eq!(p.resolve().unwrap().residuals["view.grant"], Reason::Absent);
}

#[test]
fn compose_alternatives_detect_dead_cycles_and_reject_ambiguity() {
    let mut p = ready();
    let mut alternative = p.rules[3].clone();
    alternative.task = "activate.direct".into();
    p.rules.push(alternative);
    assert_eq!(steps(&p), ["activate.direct", "activate.route"]);
    p.rules.reverse();
    assert_eq!(steps(&p), ["activate.direct", "activate.route"]);
    p.attempted.push("route.accepted".into());
    assert!(steps(&p).is_empty());
    p.rules.push(p.rules[0].clone());
    assert!(p.resolve().is_err());
    let mut p = camera();
    p.rules[0].requires.push("picture.visible".into());
    assert!(steps(&p).is_empty());
    assert!(p.unreachable(&[]).unwrap().contains(&p.goal));
    let mut p = ready();
    assert!(p
        .unreachable(&p.facts.iter().map(|f| f.id.clone()).collect::<Vec<_>>())
        .unwrap()
        .is_empty());
    add(&mut p, "selected");
    assert!(p.resolve().is_err());
    let raw = serde_json::to_string(&camera()).unwrap();
    assert!(serde_json::from_str::<Projection>(&raw.replacen('{', r#"{"goal":"a","#, 1)).is_err());
}

#[test]
fn exhausted_or_unverified_guards_never_contribute_to_an_effect() {
    for idx in [0, 2, 3, 4, 5, 6] {
        for evidence in [Evidence::Absent, Evidence::Denied, Evidence::Unknown] {
            let mut p = ready();
            p.facts[idx].evidence = evidence;
            assert!(p
                .resolve()
                .unwrap()
                .steps
                .iter()
                .all(|s| s.kind != Kind::Effect));
        }
    }
    let mut p = ready();
    p.facts[5].expires_ms = 101;
    assert_eq!(p.resolve().unwrap().steps[0].valid_until_ms, Some(101));
    p.now_ms = 101;
    assert!(steps(&p).is_empty());
    p.rules[3].requires.clear();
    assert!(p.resolve().is_err());
}
