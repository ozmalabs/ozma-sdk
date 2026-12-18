// SPDX-License-Identifier: MIT
//! Compile this test as a dependent crate against the pinned controller
//! workspace. The controller repository remains read-only.

use ozma_capability::manifest::ManifestDocument;
use ozma_capability::signing::{canonical_manifest, signing_message, ManifestKey, ManifestVerifier};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::fs;

fn unhex(value: &str) -> Vec<u8> {
    let (pairs, remainder) = value.as_bytes().as_chunks::<2>();
    assert!(remainder.is_empty());
    pairs
        .iter()
        .map(|pair| u8::from_str_radix(std::str::from_utf8(pair).unwrap(), 16).unwrap())
        .collect()
}

#[test]
fn controller_verifier_accepts_sdk_a6_vector_and_refuses_mutations() {
    let vector_path = std::env::var_os("OZMA_A6_VECTOR").expect("OZMA_A6_VECTOR");
    let vector: Value = serde_json::from_slice(&fs::read(vector_path).unwrap()).unwrap();
    assert_eq!(vector["vector"], "controller-capability-ml-dsa-65-a6-v1");
    assert_eq!(vector["signing_domain"], "ozma-controller-capability-v1");
    assert_eq!(vector["framing"], "algorithm-id-v1");
    assert_eq!(vector["algorithm"], "ml-dsa-65");

    let manifest = &vector["manifest"];
    let canonical = canonical_manifest(manifest).unwrap();
    assert_eq!(canonical, vector["canonical_manifest_utf8"].as_str().unwrap().as_bytes());
    assert_eq!(canonical, unhex(vector["canonical_manifest_hex"].as_str().unwrap()));
    let message = signing_message(
        manifest,
        vector["algorithm"].as_str().unwrap(),
        vector["key_id"].as_str().unwrap(),
    )
    .unwrap();
    assert_eq!(message, unhex(vector["signed_message_hex"].as_str().unwrap()));
    assert_eq!(
        format!("{:x}", Sha256::digest(&message)),
        vector["signed_message_sha256"].as_str().unwrap()
    );

    let public_key = unhex(vector["public_key_hex"].as_str().unwrap());
    let document_value = json!({
        "schema": "org.ozma.controller-capability/1",
        "manifest": manifest,
        "signatures": [{
            "algorithm": vector["algorithm"],
            "key_id": vector["key_id"],
            "signature": vector["signature_hex"]
        }]
    });
    let document = ManifestDocument::from_value(document_value.clone()).unwrap();
    let verifier = ManifestVerifier::default_policy(&[ManifestKey {
        algorithm: vector["algorithm"].as_str().unwrap().to_owned(),
        key_id: vector["key_id"].as_str().unwrap().to_owned(),
        public_key: public_key.clone(),
    }])
    .unwrap();
    assert_eq!(
        verifier.verify_at(&document, 1_900_000_000).unwrap(),
        [("ml-dsa-65".to_owned(), vector["key_id"].as_str().unwrap().to_owned())]
    );

    let mut tampered_value = document_value.clone();
    tampered_value["manifest"]["version"] = Value::String("1.4.0-tampered".into());
    let tampered = ManifestDocument::from_value(tampered_value).unwrap();
    assert!(verifier.verify_at(&tampered, 1_900_000_000).is_err());

    let wrong_key = ManifestVerifier::default_policy(&[ManifestKey {
        algorithm: "ml-dsa-65".into(),
        key_id: vector["key_id"].as_str().unwrap().into(),
        public_key: vec![0; public_key.len()],
    }])
    .unwrap();
    assert!(wrong_key.verify_at(&document, 1_900_000_000).is_err());
}
