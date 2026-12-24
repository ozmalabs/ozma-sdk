// SPDX-License-Identifier: MIT
use ozma_interaction::{Application, Hints, WebMethod, WebResponse, WebService};
use serde_json::{from_str, to_value, Value};

#[test]
fn console_bindings_cover_projected_tasks() {
    let app: Application = from_str(include_str!(
        "../../../conformance/golden/ozagia-application.json"
    ))
    .unwrap();
    let hints: Hints = from_str(include_str!(
        "../../../conformance/golden/ozagia-hints.json"
    ))
    .unwrap();
    let raw = include_str!("../../../spec/contracts/ozagia-console-web-draft-1.json");
    let web: WebService = from_str(raw).unwrap();
    assert_eq!(to_value(&web).unwrap(), from_str::<Value>(raw).unwrap());
    assert_eq!(web.routes["events"].response, WebResponse::SnapshotSse);
    assert_eq!(web.routes["events"].safe_get, Some(true));
    assert_eq!(web.routes["events"].subject.as_ref().unwrap().input, "id");
    assert_eq!(web.routes["events"].subject.as_ref().unwrap().output, "session");
    assert_eq!(web.routes["preview"].method, WebMethod::Post);
    assert_eq!(web.routes["preview"].status, 200);
    assert_eq!(web.routes["submit"].status, 201);
    for task in app.tasks.values() {
        assert_eq!(task.contract, web.contract);
        assert_eq!(task.revision, web.revision);
        assert!(web.routes.contains_key(&task.operation));
        assert_ne!(task.operation, "session");
    }
    for binding in hints.bindings {
        assert!(app.tasks.contains_key(&binding.task));
    }
}

#[test]
fn inspect_and_snapshot_match_only_the_requested_run() {
    use serde_json::json;
    let web: WebService = from_str(include_str!(
        "../../../spec/contracts/ozagia-console-web-draft-1.json"
    ))
    .unwrap();
    let args = json!({"id": "a".repeat(32)});
    let mut payload = json!({"schema": "ozagia.console.run.v1", "session": "a".repeat(32),
                             "state": "running", "busy": true});
    for name in ["run", "events"] {
        let subject = web.routes[name].subject.as_ref().unwrap();
        assert!(subject.matches(&args, &payload));
        assert!(!subject.matches(&json!({"id": "b".repeat(32)}), &payload));
        assert!(!subject.matches(&args, &json!({"event": "snapshot", "data": payload})));
    }
    payload.as_object_mut().unwrap().remove("session");
    assert!(!web.routes["run"]
        .subject
        .as_ref()
        .unwrap()
        .matches(&args, &payload));
}

#[test]
fn subject_uses_declared_fields_and_requires_both() {
    use ozma_interaction::WebSubject;
    use serde_json::json;
    let mut subject = WebSubject {
        input: "item".into(),
        output: "chosen".into(),
    };
    let args = json!({"item": 17});
    let payload = json!({"chosen": 17});
    assert!(subject.matches(&args, &payload));
    assert!(!subject.matches(&args, &json!({"chosen": "17"})));
    assert!(!subject.matches(&json!({}), &json!({})));
    assert!(!subject.matches(&Value::Null, &payload));
    assert!(!subject.matches(&args, &json!([17])));
    assert!(!subject.matches(&json!({}), &json!({"chosen": null})));
    subject.input.clear();
    assert!(!subject.matches(&json!({"":17}), &payload));
}

#[test]
fn route_distinguishes_snapshots_from_control_frames() {
    use serde_json::json;
    let web: WebService = from_str(include_str!(
        "../../../spec/contracts/ozagia-console-web-draft-1.json"
    ))
    .unwrap();
    let args = json!({"id":"a".repeat(32)});
    let payload = json!({"session":"a".repeat(32),"schema":"ozagia.console.run.v1","state":"running","busy":true});
    let snapshot = json!({"event":"snapshot", "data":payload});
    let events = &web.routes["events"];
    assert!(events.matches_subject(&args, &snapshot));
    assert!(!events.matches_subject(&json!({"id":"b".repeat(32)}), &snapshot));
    assert!(!events.matches_subject(&args, &payload));
    assert!(!events.matches_subject(&args, &json!({"event":"snapshot"})));
    assert!(!events.matches_subject(&args, &json!({"data":payload})));
    for event in ["problem", "end", "other"] {
        assert!(!events.matches_subject(
            &args,
            &json!({"event":event,"data":{"reason":"done","code":"busy","session":"a".repeat(32)}})
        ));
    }
    assert!(web.routes["run"].matches_subject(&args, &payload));
    assert!(!web.routes["run"].matches_subject(&args, &snapshot));
    let mut unbound = events.clone();
    unbound.subject = None;
    assert!(!unbound.matches_subject(&args, &snapshot));
}

#[test]
fn route_uses_configured_subject_inside_frame_only() {
    use serde_json::json;
    let web: WebService = from_str(include_str!(
        "../../../spec/contracts/ozagia-console-web-draft-1.json"
    ))
    .unwrap();
    let mut route = web.routes["events"].clone();
    route.subject = Some(ozma_interaction::WebSubject {
        input: "item".into(),
        output: "chosen".into(),
    });
    let args = json!({"item":17});
    assert!(route.matches_subject(&args, &json!({"event":"snapshot","data":{"chosen":17}})));
    assert!(!route.matches_subject(
        &args,
        &json!({"event":"snapshot","chosen":17,"data":{"chosen":18}})
    ));
}
