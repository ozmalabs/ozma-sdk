// SPDX-License-Identifier: MIT
//! Signature profiles, component manifests and signed release verification
//! for Ozma components and capabilities.
//!
//! Capability manifests extend [`ComponentManifest`] and are signed with
//! ML-DSA-65 ([`SignatureAlgorithm::MlDsa65V1`]). Ed25519 and legacy v1
//! envelopes stay verifiable for the migration window. Loading and running
//! components is the runtime's job and is not part of this crate.

#![forbid(unsafe_code)]

pub mod distribution;
pub mod manifest;
pub mod signing;

pub use distribution::{
    CatalogPayload, ComponentReleasePayload, DistributionError, SignedComponentCatalog,
    SignedComponentRelease, VerifiedComponentCatalog, VerifiedComponentRelease,
    DISTRIBUTION_SCHEMA_VERSION, MAX_ARTIFACT_BYTES, MAX_CATALOG_RELEASES, MAX_TARGET_TRIPLE_BYTES,
};
pub use manifest::{
    sha256_hex, validate_component_id, ComponentDependency, ComponentManifest, ComponentOrigin,
};
pub use signing::{
    canonical_json, decode_hex, decode_signature_hex, encode_hex, ml_dsa_65_public_key,
    sign_ml_dsa_65, v2_signing_message, valid_key_id, verify_signature, Ed25519Signer,
    SignatureAlgorithm, SigningError, SigningTrustStore, TrustLookupError, TrustedSigningKey,
    ED25519_PUBLIC_KEY_BYTES, ED25519_SIGNATURE_BYTES, ML_DSA_65_PUBLIC_KEY_BYTES,
    ML_DSA_65_SIGNATURE_BYTES,
};
