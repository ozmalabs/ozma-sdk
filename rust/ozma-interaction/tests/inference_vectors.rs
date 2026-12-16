// SPDX-License-Identifier: MIT
//! Independent Rust reader for the graph-only inference request digest vector.
use serde_json::Value;
use sha2::{Digest, Sha256};

const VECTORS: &str = include_str!("../../../spec/contracts/inference/conformance-vectors.json");

fn canonical_json(value: &Value) -> Vec<u8> {
    match value {
        Value::Null => b"null".to_vec(),
        Value::Bool(value) => value.to_string().into_bytes(),
        Value::Number(value) => value.to_string().into_bytes(),
        Value::String(value) => serde_json::to_vec(value).expect("JSON string serializes"),
        Value::Array(values) => {
            let mut out = Vec::new();
            out.push(b'[');
            for (index, item) in values.iter().enumerate() {
                if index != 0 {
                    out.push(b',');
                }
                out.extend(canonical_json(item));
            }
            out.push(b']');
            out
        }
        Value::Object(values) => {
            let mut keys: Vec<_> = values.keys().collect();
            keys.sort_unstable();
            let mut out = Vec::new();
            out.push(b'{');
            for (index, key) in keys.iter().enumerate() {
                if index != 0 {
                    out.push(b',');
                }
                out.extend(serde_json::to_vec(key).expect("JSON key serializes"));
                out.push(b':');
                out.extend(canonical_json(&values[*key]));
            }
            out.push(b'}');
            out
        }
    }
}

#[test]
fn inference_request_digest_matches_shared_vector() {
    let vector: Value = serde_json::from_str(VECTORS).expect("conformance vector is JSON");
    let request = &vector["request"];
    let digest = Sha256::digest(canonical_json(request));
    let observed = digest.iter().map(|byte| format!("{byte:02x}")).collect::<String>();
    assert_eq!(observed, vector["expected_request_digest"].as_str().unwrap());
}
