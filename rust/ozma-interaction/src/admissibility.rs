// SPDX-License-Identifier: MIT
//! Pure, bounded next-step resolution over a caller-authorized graph projection.
//! Inputs are observations supplied by a trusted host, never self-issued grants.
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Context {
    pub actor: String,
    pub scope: String,
    pub subject: String,
    pub incarnation: String,
    pub intent_revision: String,
    pub occurrence: String,
    pub snapshot: String,
}

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Evidence {
    Verified,
    Absent,
    Denied,
    Unknown,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Fact {
    pub id: String,
    pub context: Context,
    pub source: String,
    pub observed_ms: u64,
    pub expires_ms: u64,
    pub evidence: Evidence,
}

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Kind {
    Local,
    Observe,
    Effect,
    Decide,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Rule {
    pub task: String,
    pub kind: Kind,
    pub requires: Vec<String>,
    pub proposes: String,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Projection {
    pub format: String,
    pub context: Context,
    pub now_ms: u64,
    pub goal: String,
    pub rules: Vec<Rule>,
    pub facts: Vec<Fact>,
    /// Durable occurrence history. A receipt expiring never resets this list.
    pub attempted: Vec<String>,
}

#[derive(Clone, Copy, Debug, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Reason {
    Missing,
    Stale,
    Absent,
    Denied,
    Unknown,
    Reconcile,
}

#[derive(Clone, Debug, Serialize, PartialEq, Eq)]
pub struct Step {
    pub task: String,
    pub kind: Kind,
    pub proposes: String,
    pub requires: Vec<String>,
    pub valid_until_ms: Option<u64>,
}

#[derive(Clone, Debug, Serialize, PartialEq, Eq)]
pub struct Resolution {
    pub format: &'static str,
    pub context: Context,
    pub goal: String,
    pub evaluated_ms: u64,
    pub satisfied: bool,
    pub steps: Vec<Step>,
    pub residuals: BTreeMap<String, Reason>,
    pub dispatch_authorized: bool,
}

const MAX_TIME: u64 = 9_007_199_254_740_991;
fn id(value: &str) -> bool {
    !value.is_empty() && value.len() <= 256 && value.bytes().all(|b| b.is_ascii_graphic())
}

impl Context {
    fn valid(&self) -> bool {
        [
            &self.actor,
            &self.scope,
            &self.subject,
            &self.incarnation,
            &self.intent_revision,
            &self.occurrence,
            &self.snapshot,
        ]
        .iter()
        .all(|s| id(s))
    }
}

impl Projection {
    /// Structural reachability, assuming the given external facts can be supplied.
    /// A cycle with an independent producer is not necessarily unreachable.
    pub fn unreachable(&self, external: &[String]) -> Result<Vec<String>, &'static str> {
        self.resolve()?;
        if external.len() > 1024 || external.iter().any(|s| !id(s)) {
            return Err("invalid external inventory");
        }
        let mut possible: BTreeSet<_> = external.iter().cloned().collect();
        loop {
            let size = possible.len();
            for rule in &self.rules {
                if rule.requires.iter().all(|k| possible.contains(k)) {
                    possible.insert(rule.proposes.clone());
                }
            }
            if size == possible.len() {
                break;
            }
        }
        let mut targets = BTreeSet::from([self.goal.clone()]);
        targets.extend(self.rules.iter().map(|r| r.proposes.clone()));
        Ok(targets.difference(&possible).cloned().collect())
    }

    /// One authoritative observation per visible fact. The host filters withheld
    /// information before construction; unmatched incarnations confer no evidence.
    pub fn resolve(&self) -> Result<Resolution, &'static str> {
        if self.format != "org.ozma.admissibility/1"
            || !self.context.valid()
            || !id(&self.goal)
            || self.now_ms > MAX_TIME
            || self.rules.len() > 256
            || self.facts.len() > 1024
            || self.attempted.len() > 1024
            || self.attempted.iter().any(|x| !id(x))
        {
            return Err("invalid projection");
        }
        let mut tasks = BTreeSet::new();
        let mut producers: BTreeMap<&str, Vec<&Rule>> = BTreeMap::new();
        for rule in &self.rules {
            if !id(&rule.task)
                || !id(&rule.proposes)
                || !tasks.insert(&rule.task)
                || rule.requires.len() > 32
                || rule.requires.iter().any(|x| !id(x))
                || rule.requires.iter().collect::<BTreeSet<_>>().len() != rule.requires.len()
                || (rule.kind == Kind::Effect && rule.requires.is_empty())
            {
                return Err("invalid or duplicate rule");
            }
            producers.entry(&rule.proposes).or_default().push(rule);
        }
        let mut facts = BTreeMap::new();
        for fact in &self.facts {
            if fact.context != self.context {
                continue;
            }
            if !id(&fact.id)
                || !id(&fact.source)
                || fact.observed_ms >= fact.expires_ms
                || fact.expires_ms > MAX_TIME
                || facts.insert(fact.id.as_str(), fact).is_some()
            {
                return Err("invalid or ambiguous observation");
            }
        }
        let status = |key: &str| -> Result<u64, Reason> {
            let fact = facts.get(key).ok_or(Reason::Missing)?;
            if fact.observed_ms > self.now_ms {
                return Err(Reason::Unknown);
            }
            if self.now_ms >= fact.expires_ms {
                return Err(Reason::Stale);
            }
            match fact.evidence {
                Evidence::Verified => Ok(fact.expires_ms),
                Evidence::Denied => Err(Reason::Denied),
                Evidence::Absent => Err(Reason::Absent),
                Evidence::Unknown => Err(Reason::Unknown),
            }
        };
        let mut result = Resolution {
            format: "org.ozma.resolution/1",
            context: self.context.clone(),
            goal: self.goal.clone(),
            evaluated_ms: self.now_ms,
            satisfied: status(&self.goal).is_ok(),
            steps: vec![],
            residuals: BTreeMap::new(),
            dispatch_authorized: false,
        };
        // Each goal is expanded once. No hypothetical result becomes a fact.
        let mut pending = vec![self.goal.as_str()];
        let mut visited = BTreeSet::new();
        while let Some(goal) = pending.pop() {
            if !visited.insert(goal) {
                continue;
            }
            let Err(reason) = status(goal) else { continue };
            result.residuals.insert(goal.to_owned(), reason);
            if reason == Reason::Denied {
                continue;
            }
            if self.attempted.iter().any(|item| item == goal) {
                result.residuals.insert(goal.to_owned(), Reason::Reconcile);
                continue;
            }
            let Some(options) = producers.get(goal) else {
                continue;
            };
            for rule in options {
                let mut unmet = Vec::new();
                let mut until = None;
                for key in &rule.requires {
                    match status(key) {
                        Ok(expiry) => until = Some(until.map_or(expiry, |t: u64| t.min(expiry))),
                        Err(why) => unmet.push((key.as_str(), why)),
                    }
                }
                if unmet.is_empty() {
                    result.steps.push(Step {
                        task: rule.task.clone(),
                        kind: rule.kind,
                        proposes: rule.proposes.clone(),
                        requires: rule.requires.clone(),
                        valid_until_ms: until,
                    });
                } else if unmet.iter().any(|(_, why)| *why == Reason::Denied) {
                    for (key, why) in unmet {
                        if why == Reason::Denied {
                            result.residuals.insert(key.to_owned(), why);
                        }
                    }
                } else {
                    pending.extend(unmet.into_iter().map(|(key, _)| key));
                }
            }
        }
        result.steps.sort_by(|a, b| a.task.cmp(&b.task));
        Ok(result)
    }
}
