# Retrospective cutover evidence (Python)

`ozma_sdk.ozmapack_cutover.analyze_cutover` describes caller-confirmed history.
The caller binds one package, workload and trial to ordered unique SDK pins,
each with two distinct IDs for complete old and new attempt maps and 1–16
distinct named loss scenarios. The caller attests the identities, grant scope,
observation times, named tests and confirmation coverage. The API performs no
reads, authentication, execution, retirement, forecasting or policy choice.
Authority is `none`.

Use frozen records and exact tuples. Supply every integer boundary in the
inclusive extent, each binding in order, old then new. Each sample repeats
the trial, pin and stage. Tests are ordered `(name, bool | None)` pairs:
`intact`, then every named loss. Missing cells or test slots, duplicate pins,
wrong identities, future confirmations and reordered evidence are invalid.
An explicit false grant, failed test or fresh negative confirmation fails the
cell. Otherwise unknown values, absent confirmation or an earlier confirmation
leave it unknown. Only all true with a same-boundary confirmation qualifies.
Confirmation repeats the trial, pin and stage; trust is supplied externally.

Results are frozen, ordered like the bindings, with inclusive intervals split
into eligible, unknown and ineligible. `old` and `new` describe each instant.
`instant_switch` requires old at all earlier observed boundaries and new now;
`sustained` also requires new through the measured end. A switch boundary must
be inside the extent. Independent coverage allows either stage per pin at each
instant; synchronized coverage requires one common stage. Sustained independent
feasibility allows one boundary per pin; synchronized requires a common boundary.
Conjunction propagates failure first; alternatives propagate success first.
An unresolved result is `None`. No inference beyond the supplied grid.

All limits are inclusive exact integers (booleans excluded). Positions are
0 through 2^63−1. Names are printable, trimmed, 1–128 characters. Pin digests
are 64 lowercase hexadecimal characters. For N boundaries and P pins (1–64),
preflight charges N, 2NP samples, 2N times the sum of per-pin test counts
including intact, and N(4P+6) output states before compression. Caller limits
cannot exceed 4096, 65536, 524288 and 262144 respectively. Invalid or over-budget
input raises `ValueError` before grid-sized analysis allocation; no partial result.
