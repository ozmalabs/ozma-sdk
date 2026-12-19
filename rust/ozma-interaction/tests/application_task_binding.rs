// SPDX-License-Identifier: MIT
use ozma_interaction::{Application, Task};
use serde_json::{json, Value};

const GOLDEN: &str = include_str!("../../../conformance/golden/application-interaction.json");

fn golden_application() -> Value {
    serde_json::from_str::<Value>(GOLDEN).unwrap()["application"].clone()
}

fn decode(value: &Value) -> Result<Application, serde_json::Error> {
    serde_json::from_value(value.clone())
}

fn task_mutation(task_id: &str, field: &str, replacement: Option<Value>) -> Value {
    let mut app = golden_application();
    let task = app["tasks"][task_id].as_object_mut().unwrap();
    match replacement {
        Some(value) => {
            task.insert(field.to_owned(), value);
        }
        None => {
            task.remove(field);
        }
    }
    app
}

#[test]
fn golden_application_tasks_deserialize_and_round_trip() {
    let expected = golden_application();
    let decoded: Application = serde_json::from_value(expected.clone()).unwrap();
    let encoded = serde_json::to_value(decoded).unwrap();
    assert_eq!(encoded, expected);

    assert_eq!(expected["tasks"]["nodes.list"]["confirmation"], false);
    assert_eq!(expected["tasks"]["focus.activate"]["confirmation"], true);
    assert_eq!(expected["tasks"]["nodes.list"]["updates"], "nodes");
    assert!(expected["tasks"]["nodes.inspect"].get("updates").is_none());
}

#[test]
fn renamed_task_field_and_wrong_confirmation_are_rejected() {
    let mut renamed = task_mutation("nodes.list", "operationName", Some(json!("list")));
    // Check the unknown field independently of the missing required field.
    assert!(decode(&renamed).is_err());
    renamed["tasks"]["nodes.list"]
        .as_object_mut()
        .unwrap()
        .remove("operation");
    assert!(decode(&renamed).is_err());

    for wrong_type in [json!("false"), json!(0), Value::Null] {
        let mutated = task_mutation("nodes.list", "confirmation", Some(wrong_type));
        assert!(decode(&mutated).is_err());
    }
}

#[test]
fn permissions_missing_is_rejected_but_empty_and_duplicate_lists_deserialize() {
    let missing = task_mutation("nodes.list", "permissions", None);
    assert!(decode(&missing).is_err());

    // JSON Schema requires an array of unique permission IDs but does not set
    // minItems, so an empty list is schema-valid and serde accepts it too.
    let empty = task_mutation("nodes.list", "permissions", Some(json!([])));
    let decoded = decode(&empty).unwrap();
    assert!(decoded.tasks["nodes.list"].permissions.is_empty());

    // Serde validates the Vec element types, not JSON Schema uniqueItems.
    let duplicate = task_mutation(
        "nodes.list",
        "permissions",
        Some(json!(["nodes.read", "nodes.read"])),
    );
    let decoded = decode(&duplicate).unwrap();
    assert_eq!(
        decoded.tasks["nodes.list"].permissions,
        ["nodes.read", "nodes.read"]
    );
}

#[test]
fn updates_absent_empty_and_null_have_distinct_or_collapsed_serde_behavior() {
    let absent = golden_application();
    let absent_decoded = decode(&absent).unwrap();
    assert_eq!(absent_decoded.tasks["nodes.inspect"].updates, None);
    assert!(
        serde_json::to_value(absent_decoded).unwrap()["tasks"]["nodes.inspect"]
            .get("updates")
            .is_none()
    );

    // Empty is represented as Some("") and retained by serialization, though
    // it violates the registered schema's nonempty identifier constraint.
    let empty = task_mutation("nodes.inspect", "updates", Some(json!("")));
    let empty_decoded = decode(&empty).unwrap();
    assert_eq!(
        empty_decoded.tasks["nodes.inspect"].updates.as_deref(),
        Some("")
    );
    assert_eq!(
        serde_json::to_value(empty_decoded).unwrap()["tasks"]["nodes.inspect"]["updates"],
        ""
    );

    // Serde Option<String> accepts explicit null as None; serialization then
    // omits the field. Thus absent and null presence cannot round-trip apart,
    // and null is schema-invalid even though deserialization accepts it.
    let null = task_mutation("nodes.inspect", "updates", Some(Value::Null));
    let null_decoded = decode(&null).unwrap();
    assert_eq!(null_decoded.tasks["nodes.inspect"].updates, None);
    let null_roundtrip = serde_json::to_value(null_decoded).unwrap();
    assert!(null_roundtrip["tasks"]["nodes.inspect"]
        .get("updates")
        .is_none());
    assert_ne!(null_roundtrip, null);
    assert_eq!(null_roundtrip, absent);
}

#[test]
fn empty_tasks_deserialize_even_though_schema_requires_one_task() {
    let mut empty = golden_application();
    empty["tasks"] = json!({});
    let decoded = decode(&empty).unwrap();
    assert!(decoded.tasks.is_empty());
}

#[test]
fn task_serde_shape_matches_the_public_record_types() {
    let task: Task =
        serde_json::from_value(golden_application()["tasks"]["focus.activate"].clone()).unwrap();
    assert!(task.confirmation);
    assert_eq!(task.updates.as_deref(), Some("focus"));
}
