// SPDX-License-Identifier: MIT
//! Consumer-side request shape for a host-owned lease coordinator.
//!
//! Ozagia's B3 coordinator owns the task claim; OzmaOS's local lease coordinator
//! owns host admission/fencing. This example only emits a bounded request. It
//! never self-grants capacity or treats the task claim as a resource lease.
use serde::Serialize;

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct TaskClaim {
    source: String,
    task_id: String,
    claim_epoch: u64,
    claim_receipt: String,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct ResourceVector {
    cpu_millis: u64,
    memory_bytes: u64,
    process_count: u64,
    storage_bytes: u64,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct LeaseRequest {
    request: LeaseClaim,
    expected_revision: u64,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct LeaseClaim {
    request_id: String,
    expected_host_epoch: u64,
    owner: Owner,
    task_claim: TaskClaim,
    workload_digest: String,
    resources: ResourceVector,
    retained_shared_memory_bytes: u64,
    ttl_ms: u64,
    minimum_enforcement: &'static str,
}

#[derive(Debug, Serialize)]
struct Owner {
    mesh: String,
    id: String,
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let request = LeaseRequest {
        expected_revision: 12,
        request: LeaseClaim {
            request_id: "b3-attempt-42-host-reservation".into(),
            expected_host_epoch: 4,
            owner: Owner {
                mesh: "local".into(),
                id: "ozagia-bootstrap".into(),
            },
            task_claim: TaskClaim {
                source: "ozagia-bootstrap".into(),
                task_id: "B3".into(),
                claim_epoch: 9,
                claim_receipt: "task-claim-receipt-9".into(),
            },
            workload_digest: "a".repeat(64),
            resources: ResourceVector {
                cpu_millis: 1500,
                memory_bytes: 6 * 1024 * 1024 * 1024,
                process_count: 4,
                storage_bytes: 1024 * 1024,
            },
            retained_shared_memory_bytes: 512 * 1024 * 1024,
            ttl_ms: 60_000,
            minimum_enforcement: "hard",
        },
    };
    println!("{}", serde_json::to_string_pretty(&request)?);
    Ok(())
}
