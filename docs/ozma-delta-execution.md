# OzmaDelta follow-up plan — 2026-12-21

Target: qualify three opt-in Python bindings against the existing local authority. Keep data publication at the authority. No production rollout, cloud resources or credentials are required.

| Work | Acceptance gate |
|---|---|
| Review hosted checks and reproduce offline failures | Check the SDK workflows and the Ozagia portfolio binary in a clean Cargo environment. Prepare locked dependencies before offline tests. |
| Authenticate S3 callers | Reject missing or unknown client certificates and ungranted bucket operations. Keep local anonymous use separate. Test a real TLS connection. |
| Distribute analytical steps | Dispatch only declared pinned inputs to independent workers, verify request and engine identity, bound requests and responses, reject failures, and match sequential results. Test a dependent stage after parallel upstream queries. |
| Independently verify code | Check equivalence over mathematical integers with a solver. Reject unsupported language features, counterexamples, missing verification and mismatched evidence. Test the actual authority. |
| Integration | Run core and Python conformance, real clients where installed, and document tested limits. |

Dependencies: worker transport consumes the warehouse execution hook. The S3 and proof bindings share the existing authority but are independently optional. Rollback: stop worker endpoints and select local compute. Keep protected buckets protected if a verifier or client credential is unavailable. Do not switch to anonymous access to work around a failed security check.

## Results

- The five SDK workflows for `a318c2f` passed. Ozagia `a5a52b2f` failed on the portfolio and split-project tests. A fresh Cargo home reproduced an offline `serde_json` resolution failure. After a locked online build of the portfolio client, both affected test files passed offline (72 tests). The proposed workflow adds this build before the sharded tests. A hosted rerun is still needed, particularly for timing-sensitive failures.
- Full SDK core and Python conformance: 662 passed, 8 skipped with the optional Z3 solver, live FUSE, boto3, rclone and rsync enabled. Run `PYTHONPATH=python OZMA_TEST_FUSE=1 python3 -m pytest -q conformance/suites/core conformance/suites/python` with the CI dependencies and optional tools installed.
- [S3 client authentication](../examples/ozmafs/s3.md#mutual-tls) passed with temporary CA-issued certificates, including a trusted but ungranted client and missing credentials. No production credentials were used.
- [Warehouse workers](../examples/warehouse/README.md#concurrent-and-remote-compute) passed threaded, local process and two TLS endpoint tests. The endpoints were on one host. Result rows and manifest ID matched local execution. Multi-host failure, sustained load, tenant isolation and availability have not been qualified.
- [Integer predicate proof](../examples/warehouse/README.md#integer-predicate-proof) passed with Z3 5.5.0. The approved predicate was `2*n < 18`; a candidate differing at one billion was rejected. A mismatched verifier under the same rule ID could not publish its different claim. The checked model excludes arbitrary Python programs and machine overflow.
