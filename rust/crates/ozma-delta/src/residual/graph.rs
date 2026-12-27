// SPDX-License-Identifier: MIT
//! Conservative composition of residuals for one scheduled alternative.
use super::{Candidate, ErrorEvidence, Subject};

#[derive(Clone, Copy, Debug)]
pub enum Transfer {
    /// Independent measurement of the actual output, including inherited error.
    /// Parents still count towards cost, even after a verified correction.
    Observed(ErrorEvidence),
    /// Non-expanding transform of one input or disjoint regions under a max norm.
    Max { local: ErrorEvidence },
    /// Each input can contribute its full error to the same output sample.
    Sum { local: ErrorEvidence },
}

#[derive(Clone, Copy, Debug)]
pub struct Step<'a> {
    pub subject: Subject<'a>,
    /// Unique earlier steps in this schedule. Shared dependencies are legal.
    pub inputs: &'a [usize],
    pub transfer: Transfer,
    pub bytes: u64,
    pub duration_us: u64,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Invalid {
    Empty,
    Subject(usize),
    Dependency(usize),
    Transfer(usize),
    Unused(usize),
    CostOverflow,
}

fn combine(a: ErrorEvidence, b: ErrorEvidence, max: bool) -> ErrorEvidence {
    use ErrorEvidence::*;
    let magnitude = |e| match e {
        Identical => Some(0),
        Measured(n) | UpperBound(n) => Some(n),
        Unknown => None,
    };
    if a == Identical && b == Identical {
        return Identical;
    }
    match (magnitude(a), magnitude(b)) {
        (Some(x), Some(y)) if max => UpperBound(x.max(y)),
        (Some(x), Some(y)) => x.checked_add(y).map_or(Unknown, UpperBound),
        _ => Unknown,
    }
}

/// Build a candidate whose action is the per-step evidence trace. The final
/// step names the requested output. Costs assume serial execution and include
/// each step once. Providers must justify the transfer rule and input bindings.
pub fn compose<'a>(steps: &[Step<'a>]) -> Result<Candidate<'a, Vec<ErrorEvidence>>, Invalid> {
    let subject = steps.last().ok_or(Invalid::Empty)?.subject;
    let mut trace = Vec::with_capacity(steps.len());
    let mut last_use = vec![None; steps.len()];
    let (mut bytes, mut duration_us) = (0u64, 0u64);
    for (i, step) in steps.iter().enumerate() {
        let s = step.subject;
        if s.metric != subject.metric
            || [s.scope, s.revision, s.metric]
                .iter()
                .any(|v| v.trim().is_empty())
        {
            return Err(Invalid::Subject(i));
        }
        let mut inherited = ErrorEvidence::Identical;
        for &parent in step.inputs {
            if parent >= i || last_use[parent] == Some(i) {
                return Err(Invalid::Dependency(i));
            }
            last_use[parent] = Some(i);
            inherited = combine(
                inherited,
                trace[parent],
                matches!(step.transfer, Transfer::Max { .. }),
            );
        }
        let output = match step.transfer {
            Transfer::Observed(e) => e,
            Transfer::Max { local } | Transfer::Sum { local } if !step.inputs.is_empty() => {
                combine(inherited, local, false)
            }
            _ => return Err(Invalid::Transfer(i)),
        };
        trace.push(output);
        bytes = bytes.checked_add(step.bytes).ok_or(Invalid::CostOverflow)?;
        duration_us = duration_us
            .checked_add(step.duration_us)
            .ok_or(Invalid::CostOverflow)?;
    }
    if let Some(i) = last_use[..steps.len() - 1].iter().position(Option::is_none) {
        return Err(Invalid::Unused(i));
    }
    let error = trace[steps.len() - 1];
    Ok(Candidate {
        subject,
        action: trace,
        error,
        bytes,
        duration_us,
    })
}

#[cfg(test)]
mod tests {
    use super::{ErrorEvidence::*, Transfer::*, *};

    const ROOT: Step = Step {
        subject: Subject {
            scope: "sensor",
            revision: "1",
            metric: "max-abs/1",
        },
        transfer: Observed(Measured(3)),
        inputs: &[],
        bytes: 4,
        duration_us: 5,
    };

    #[test]
    fn diamond_charges_shared_work_once_but_counts_both_error_paths() {
        let mut steps = [
            ROOT,
            Step {
                inputs: &[0],
                transfer: Max { local: Measured(1) },
                ..ROOT
            },
            Step {
                inputs: &[0],
                transfer: Max {
                    local: UpperBound(2),
                },
                ..ROOT
            },
            Step {
                inputs: &[1, 2],
                transfer: Sum { local: Measured(1) },
                ..ROOT
            },
        ];
        let result = compose(&steps).unwrap();
        assert_eq!((result.bytes, result.duration_us), (16, 20));
        assert_eq!(
            result.action,
            [Measured(3), UpperBound(4), UpperBound(5), UpperBound(10)]
        );
        steps[3].transfer = Max { local: Measured(1) };
        assert_eq!(compose(&steps).unwrap().error, UpperBound(6));
    }

    #[test]
    fn unknown_or_overflow_needs_fresh_evidence() {
        let child = Step {
            inputs: &[0],
            transfer: Sum { local: Measured(1) },
            ..ROOT
        };
        for error in [Unknown, UpperBound(u64::MAX)] {
            let root = Step {
                transfer: Observed(error),
                ..ROOT
            };
            assert_eq!(compose(&[root, child]).unwrap().error, Unknown);
            let reset = Step {
                inputs: &[1],
                transfer: Observed(Identical),
                ..ROOT
            };
            let verified = compose(&[root, child, reset]).unwrap();
            assert_eq!((verified.error, verified.bytes), (Identical, 12));
        }
        let zero = Step {
            transfer: Observed(Measured(0)),
            ..ROOT
        };
        let copy = Step {
            transfer: Max { local: Identical },
            ..child
        };
        assert_eq!(compose(&[zero, copy]).unwrap().error, UpperBound(0));
    }

    #[test]
    fn invalid_schedules_fail_closed() {
        assert_eq!(compose(&[]).unwrap_err(), Invalid::Empty);
        assert_eq!(compose(&[ROOT, ROOT]).unwrap_err(), Invalid::Unused(0));
        let check = |step| compose(&[ROOT, step]).unwrap_err();
        for inputs in [&[0, 0][..], &[1], &[usize::MAX]] {
            assert_eq!(check(Step { inputs, ..ROOT }), Invalid::Dependency(1));
        }
        assert_eq!(
            check(Step {
                transfer: Max { local: Identical },
                ..ROOT
            }),
            Invalid::Transfer(1)
        );
        assert_eq!(
            check(Step {
                inputs: &[0],
                bytes: u64::MAX,
                ..ROOT
            }),
            Invalid::CostOverflow
        );
        assert_eq!(
            check(Step {
                inputs: &[0],
                duration_us: u64::MAX,
                ..ROOT
            }),
            Invalid::CostOverflow
        );
        let mismatch = Step {
            subject: Subject {
                metric: "other",
                ..ROOT.subject
            },
            ..ROOT
        };
        assert_eq!(compose(&[ROOT, mismatch]).unwrap_err(), Invalid::Subject(0));
    }
}
