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
