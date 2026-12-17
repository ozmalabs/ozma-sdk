// SPDX-License-Identifier: MIT
//! Portable, host-independent checker for Interface Intent draft 1 decisions.
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Outcome {
    Satisfied,
    Violated,
    Unknown,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Condition {
    Active,
    Inactive,
    Unknown,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Verdict {
    Admitted,
    Partial,
    Refused,
    Conflict,
    Unknown,
    BudgetExhausted,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RuleResult {
    pub id: String,
    pub condition: Condition,
    pub outcome: Outcome,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Witness {
    pub outcome: Outcome,
    pub arguments: Value,
}

/// A proposed subject binding. `writer` distinguishes the effect-owning
/// surface from read-only mirrored views; neither is itself an authorization.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Binding {
    pub subject: String,
    pub surface: String,
    pub generation: u64,
    pub writer: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Resolution {
    pub verdict: Verdict,
    pub rules: Vec<RuleResult>,
    pub bindings: Vec<Binding>,
    pub evaluations: usize,
}

fn field<'a>(root: &'a Value, path: &str) -> Option<&'a Value> {
    path.split('.')
        .try_fold(root, |value, part| value.get(part))
}

fn evaluate_condition(condition: Option<&Value>, snapshot: &Value) -> Condition {
    let Some(condition) = condition else {
        return Condition::Active;
    };
    let Some(path) = condition.get("snapshot_field").and_then(Value::as_str) else {
        return Condition::Unknown;
    };
    let Some(actual) = field(snapshot, path) else {
        return Condition::Unknown;
    };
    let Some(expected) = condition.get("value") else {
        return Condition::Unknown;
    };
    match condition.get("operator").and_then(Value::as_str) {
        Some("equals") if actual == expected => Condition::Active,
        Some("equals") => Condition::Inactive,
        Some("not-equals") if actual != expected => Condition::Active,
        Some("not-equals") => Condition::Inactive,
        _ => Condition::Unknown,
    }
}

fn evaluate_expression(
    expression: &Value,
    witnesses: &BTreeMap<(String, String), Witness>,
    steps: &mut usize,
    budget: usize,
) -> Result<Outcome, ()> {
    *steps += 1;
    if *steps > budget {
        return Err(());
    }
    if let Some(items) = expression.get("all").and_then(Value::as_array) {
        if items.is_empty() {
            return Ok(Outcome::Unknown);
        }
        let mut unknown = false;
        for item in items {
            match evaluate_expression(item, witnesses, steps, budget)? {
                Outcome::Violated => return Ok(Outcome::Violated),
                Outcome::Unknown => unknown = true,
                Outcome::Satisfied => (),
            }
        }
        return Ok(if unknown {
            Outcome::Unknown
        } else {
            Outcome::Satisfied
        });
    }
    if let Some(items) = expression.get("any").and_then(Value::as_array) {
        if items.is_empty() {
            return Ok(Outcome::Unknown);
        }
        let mut unknown = false;
        for item in items {
            match evaluate_expression(item, witnesses, steps, budget)? {
                Outcome::Satisfied => return Ok(Outcome::Satisfied),
                Outcome::Unknown => unknown = true,
                Outcome::Violated => (),
            }
        }
        return Ok(if unknown {
            Outcome::Unknown
        } else {
            Outcome::Violated
        });
    }
    let Some(name) = expression.get("name").and_then(Value::as_str) else {
        return Ok(Outcome::Unknown);
    };
    let Some(subject) = expression.get("subject").and_then(Value::as_str) else {
        return Ok(Outcome::Unknown);
    };
    const KNOWN: &[&str] = &[
        "perceptible-together",
        "reachable",
        "same-surface",
        "single-writer",
        "guard-sequence",
        "feedback-confirmed",
    ];
    if !KNOWN.contains(&name) {
        return Ok(Outcome::Unknown);
    }
    let Some(witness) = witnesses.get(&(name.to_owned(), subject.to_owned())) else {
        return Ok(Outcome::Unknown);
    };
    let expected = expression
        .get("arguments")
        .cloned()
        .unwrap_or_else(|| Value::Object(Default::default()));
    if witness.arguments != expected {
        return Ok(Outcome::Unknown);
    }
    Ok(witness.outcome)
}

fn group_check(
    intent: &Value,
    bindings: &[Binding],
    steps: &mut usize,
    budget: usize,
) -> Result<(bool, bool), ()> {
    let mut conflict = false;
    let mut unknown = false;
    let empty = Vec::new();
    for group in intent
        .get("groups")
        .and_then(Value::as_array)
        .unwrap_or(&empty)
    {
        *steps += 1;
        if *steps > budget {
            return Err(());
        }
        let members: Vec<_> = group
            .get("members")
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
            .collect();
        let relations: BTreeSet<_> = group
            .get("relations")
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
            .collect();
        let assigned: Vec<_> = bindings
            .iter()
            .filter(|b| members.contains(&b.subject.as_str()))
            .collect();
        if relations.contains("same-surface") || relations.contains("indivisible") {
            if assigned.len() < members.len() {
                unknown = true;
            } else if assigned
                .iter()
                .map(|b| b.surface.as_str())
                .collect::<BTreeSet<_>>()
                .len()
                != 1
            {
                conflict = true;
            }
        }
        if relations.contains("writer-exclusivity") {
            if assigned.len() < members.len() {
                unknown = true;
            } else if assigned.iter().filter(|b| b.writer).count() > 1 {
                conflict = true;
            }
        }
    }
    Ok((conflict, unknown))
}

fn valid_references(intent: &Value) -> bool {
    let mut ids = BTreeSet::new();
    for collection in ["content", "controls", "tasks", "groups", "rules"] {
        let Some(items) = intent.get(collection).and_then(Value::as_array) else {
            return false;
        };
        for item in items {
            let Some(id) = item.get("id").and_then(Value::as_str) else {
                return false;
            };
            if !ids.insert((collection, id)) {
                return false;
            }
        }
    }
    let mut subjects = BTreeSet::new();
    for collection in ["content", "controls", "tasks"] {
        for item in intent[collection].as_array().into_iter().flatten() {
            let Some(id) = item.get("id").and_then(Value::as_str) else {
                return false;
            };
            subjects.insert(id);
        }
    }
    for rule in intent["rules"].as_array().into_iter().flatten() {
        let Some(refs) = rule.get("subjects").and_then(Value::as_array) else {
            return false;
        };
        if refs
            .iter()
            .any(|r| r.as_str().is_none_or(|id| !subjects.contains(id)))
        {
            return false;
        }
    }
    for group in intent["groups"].as_array().into_iter().flatten() {
        let Some(refs) = group.get("members").and_then(Value::as_array) else {
            return false;
        };
        if refs
            .iter()
            .any(|r| r.as_str().is_none_or(|id| !subjects.contains(id)))
        {
            return false;
        }
    }
    true
}

/// Check a proposed resolution without selecting targets or granting effects.
/// Unknown and missing evidence never admit a `must` rule. The budget counts
/// each expression node and group inspected; exhaustion is distinct from conflict.
pub fn verify(
    intent: &Value,
    snapshot: &Value,
    witnesses: &BTreeMap<(String, String), Witness>,
    bindings: Vec<Binding>,
    budget: usize,
) -> Resolution {
    let mut steps = 0;
    let mut rules = Vec::new();
    if !valid_references(intent) {
        return Resolution {
            verdict: Verdict::Refused,
            rules,
            bindings,
            evaluations: steps,
        };
    }
    let mut failed_must = false;
    let mut uncertain = false;
    let empty = Vec::new();
    for rule in intent
        .get("rules")
        .and_then(Value::as_array)
        .unwrap_or(&empty)
    {
        steps += 1;
        if steps > budget {
            return Resolution {
                verdict: Verdict::BudgetExhausted,
                rules,
                bindings,
                evaluations: steps,
            };
        }
        let id = rule
            .get("id")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_owned();
        let strength = rule.get("strength").and_then(Value::as_str);
        if !matches!(strength, Some("must" | "should" | "may")) {
            return Resolution {
                verdict: Verdict::Refused,
                rules,
                bindings,
                evaluations: steps,
            };
        }
        let condition = evaluate_condition(rule.get("condition"), snapshot);
        let outcome = match condition {
            Condition::Inactive => Outcome::Satisfied,
            _ => match rule.get("expression") {
                Some(expr) => match evaluate_expression(expr, witnesses, &mut steps, budget) {
                    Ok(outcome) => outcome,
                    Err(()) => {
                        return Resolution {
                            verdict: Verdict::BudgetExhausted,
                            rules,
                            bindings,
                            evaluations: steps,
                        }
                    }
                },
                None => Outcome::Unknown,
            },
        };
        if strength == Some("must") {
            match (condition, outcome) {
                (Condition::Inactive, _) | (Condition::Active, Outcome::Satisfied) => (),
                (Condition::Unknown, _) | (_, Outcome::Unknown) => uncertain = true,
                (_, Outcome::Violated) => failed_must = true,
            }
        }
        rules.push(RuleResult {
            id,
            condition,
            outcome,
        });
    }
    let (conflict, group_unknown) = match group_check(intent, &bindings, &mut steps, budget) {
        Ok(value) => value,
        Err(()) => {
            return Resolution {
                verdict: Verdict::BudgetExhausted,
                rules,
                bindings,
                evaluations: steps,
            }
        }
    };
    let stale = bindings
        .iter()
        .any(|b| snapshot.get("generation").and_then(Value::as_u64) != Some(b.generation));
    let verdict = if conflict || failed_must {
        Verdict::Conflict
    } else if stale {
        Verdict::Refused
    } else if uncertain || group_unknown {
        Verdict::Unknown
    } else if rules.iter().any(|r| r.condition == Condition::Unknown) {
        Verdict::Unknown
    } else {
        Verdict::Admitted
    };
    Resolution {
        verdict,
        rules,
        bindings,
        evaluations: steps,
    }
}
