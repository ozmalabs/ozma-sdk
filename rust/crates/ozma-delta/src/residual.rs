// SPDX-License-Identifier: MIT
//! Consumer-specific admission for a reconstruction. No mutation or ledger effects.
//! Use one monotonic clock and one integer distance metric per comparison.

pub mod graph;

/// Bind the metric to its units, aggregation and version. The revision names
/// the intended target, not the prediction used to reconstruct it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Subject<'a> {
    pub scope: &'a str,
    pub revision: &'a str,
    pub metric: &'a str,
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub enum Tolerance {
    #[default]
    Exact,
    AtMost(u64),
}

/// A measured zero under a perceptual metric does not establish equality.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ErrorEvidence {
    Identical,
    Measured(u64),
    UpperBound(u64),
    Unknown,
}

#[derive(Debug, Clone, Copy)]
pub struct Request<'a> {
    pub subject: Subject<'a>,
    pub tolerance: Tolerance,
    pub deadline_us: u64,
    pub budget_bytes: u64,
}

/// The caller supplies evidence for the actual output of this operation.
#[derive(Debug, Clone, Copy)]
pub struct Candidate<'a, T> {
    pub subject: Subject<'a>,
    pub action: T,
    pub error: ErrorEvidence,
    pub bytes: u64,
    pub duration_us: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Refusal {
    Subject,
    Expired,
    Budget,
    UnknownError,
    Distortion,
}

impl Request<'_> {
    /// Return the accepted error or conservative bound. The deadline is exclusive.
    pub fn assess<T>(&self, now_us: u64, candidate: &Candidate<'_, T>) -> Result<u64, Refusal> {
        let s = self.subject;
        if s != candidate.subject
            || [s.scope, s.revision, s.metric]
                .iter()
                .any(|v| v.trim().is_empty())
        {
            return Err(Refusal::Subject);
        }
        if candidate.duration_us >= self.deadline_us.saturating_sub(now_us) {
            return Err(Refusal::Expired);
        }
        if candidate.bytes > self.budget_bytes {
            return Err(Refusal::Budget);
        }
        match (self.tolerance, candidate.error) {
            (_, ErrorEvidence::Identical) => Ok(0),
            (_, ErrorEvidence::Unknown) => Err(Refusal::UnknownError),
            (Tolerance::AtMost(max), ErrorEvidence::Measured(n) | ErrorEvidence::UpperBound(n))
                if n <= max =>
            {
                Ok(n)
            }
            _ => Err(Refusal::Distortion),
        }
    }

    /// Shared ordering for streamed searches and materialized option lists.
    pub fn rank<T>(
        &self,
        now_us: u64,
        candidate: &Candidate<'_, T>,
    ) -> Result<(u64, u64, u64), Refusal> {
        self.assess(now_us, candidate)
            .map(|error| (candidate.bytes, error, candidate.duration_us))
    }

    /// Prefer the least traffic within tolerance, then smaller error, then
    /// shorter duration. Equal candidates retain the caller's ordering.
    pub fn choose<'a, 's, T>(
        &self,
        now_us: u64,
        options: &'a [Candidate<'s, T>],
    ) -> Option<&'a Candidate<'s, T>> {
        options
            .iter()
            .filter_map(|c| self.rank(now_us, c).ok().map(|key| (key, c)))
            .min_by_key(|(key, _)| *key)
            .map(|(_, c)| c)
    }
}

/// Signed residual for a scalar integer reconstruction, including both extremes.
pub fn remaining(target: i64, reconstructed: i64) -> i128 {
    i128::from(target) - i128::from(reconstructed)
}

#[cfg(test)]
mod tests {
    use super::*;

    const SENSOR: Subject = Subject {
        scope: "probe/2",
        revision: "19",
        metric: "absolute-millikelvin/1",
    };
    const REQUEST: Request = Request {
        subject: SENSOR,
        tolerance: Tolerance::AtMost(2),
        deadline_us: 100,
        budget_bytes: 8,
    };
    const KEEP: Candidate<&str> = Candidate {
        subject: SENSOR,
        action: "keep",
        error: ErrorEvidence::Measured(2),
        bytes: 0,
        duration_us: 0,
    };

    #[test]
    fn exact_requires_identity_even_when_metric_rounds_to_zero() {
        let exact = Request {
            tolerance: Tolerance::default(),
            ..REQUEST
        };
        for error in [ErrorEvidence::Measured(0), ErrorEvidence::UpperBound(0)] {
            assert_eq!(
                exact.assess(0, &Candidate { error, ..KEEP }),
                Err(Refusal::Distortion)
            );
        }
        assert_eq!(
            exact.assess(
                0,
                &Candidate {
                    error: ErrorEvidence::Identical,
                    ..KEEP
                }
            ),
            Ok(0)
        );
    }

    #[test]
    fn sensor_tradeoff_depends_on_consumer_and_remaining_lifetime() {
        let options = [
            KEEP,
            Candidate {
                action: "refine",
                error: ErrorEvidence::UpperBound(1),
                bytes: 2,
                duration_us: 5,
                ..KEEP
            },
            Candidate {
                action: "replace",
                error: ErrorEvidence::Identical,
                bytes: 8,
                duration_us: 2,
                ..KEEP
            },
        ];
        let tight = Request {
            tolerance: Tolerance::AtMost(1),
            ..REQUEST
        };
        assert_eq!(REQUEST.choose(0, &options).unwrap().action, "keep");
        assert_eq!(tight.choose(0, &options).unwrap().action, "refine");
        assert_eq!(tight.choose(95, &options).unwrap().action, "replace");
        assert!(tight.choose(98, &options).is_none());
        assert!(REQUEST.choose(100, &options).is_none());
    }

    #[test]
    fn rejects_unrelated_or_unbounded_evidence() {
        for subject in [
            Subject {
                revision: "18",
                ..SENSOR
            },
            Subject {
                scope: "probe/1",
                ..SENSOR
            },
            Subject {
                metric: "degrees",
                ..SENSOR
            },
        ] {
            assert_eq!(
                REQUEST.assess(0, &Candidate { subject, ..KEEP }),
                Err(Refusal::Subject)
            );
        }
        assert_eq!(
            REQUEST.assess(
                0,
                &Candidate {
                    error: ErrorEvidence::Unknown,
                    ..KEEP
                }
            ),
            Err(Refusal::UnknownError)
        );
        assert_eq!(
            REQUEST.assess(0, &Candidate { bytes: 9, ..KEEP }),
            Err(Refusal::Budget)
        );
        assert_eq!(
            REQUEST.assess(
                1,
                &Candidate {
                    duration_us: u64::MAX,
                    ..KEEP
                }
            ),
            Err(Refusal::Expired)
        );
        assert_eq!(remaining(i64::MIN, i64::MAX), -i128::from(u64::MAX));
    }
}
