// SPDX-License-Identifier: MIT
//! Draft wire bindings. Validate schemas and resolve service contracts before use.
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeMap;

pub mod interface_intent;
pub mod admissibility;
pub mod terminal_resize;

/// Static same-origin transport metadata, separate from the renderer and session.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct WebService {
    pub schema: WebServiceVersion,
    pub contract: String,
    pub revision: String,
    pub origin: WebOrigin,
    pub csrf_header: String,
    pub routes: BTreeMap<String, WebRoute>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub enum WebServiceVersion {
    #[serde(rename = "org.ozma.web-service/1")]
    V1,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub enum WebOrigin {
    #[serde(rename = "same-origin")]
    SameOrigin,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct WebRoute {
    pub method: WebMethod,
    pub path: String,
    pub status: u16,
    pub response: WebResponse,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub safe_get: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub subject: Option<WebSubject>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct WebSubject {
    pub input: String,
    pub output: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "UPPERCASE")]
pub enum WebMethod {
    Get,
    Post,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "kebab-case")]
pub enum WebResponse {
    Json,
    SnapshotSse,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Application {
    pub schema: ApplicationVersion,
    pub app_id: String,
    pub revision: String,
    pub state: BTreeMap<String, Slot>,
    pub tasks: BTreeMap<String, Task>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub enum ApplicationVersion {
    #[serde(rename = "org.ozma.application/1")]
    V1,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Slot {
    pub owner: Owner,
    pub value: Value,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "lowercase")]
pub enum Owner {
    Local,
    Service,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Task {
    pub contract: String,
    pub revision: String,
    pub operation: String,
    pub permissions: Vec<String>,
    pub confirmation: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub updates: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub enum InteractionVersion {
    #[serde(rename = "org.ozma.interaction/1")]
    V1,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Interaction {
    pub schema: InteractionVersion,
    pub app_id: String,
    pub revision: String,
    #[serde(flatten)]
    pub event: Event,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(tag = "kind", rename_all = "lowercase", deny_unknown_fields)]
pub enum Event {
    Local {
        slot: String,
        value: Value,
    },
    Invoke {
        task: String,
        request_id: String,
        arguments: BTreeMap<String, Value>,
    },
    Return {
        task: String,
        request_id: String,
        value: Value,
    },
    Fail {
        task: String,
        request_id: String,
        error: String,
        detail: Value,
    },
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub enum HintsVersion {
    #[serde(rename = "org.ozma.presentation-hints/1")]
    V1,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Hints {
    pub schema: HintsVersion,
    pub app_id: String,
    pub revision: String,
    pub bindings: Vec<Binding>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "lowercase")]
pub enum Surface {
    Native,
    Web,
    Tui,
    Cli,
    Voice,
    Spatial,
    Device,
    Automation,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Binding {
    pub task: String,
    pub surface: Surface,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub label: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub group: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub preferred: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub widget: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub keys: Option<Vec<String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub phrases: Option<Vec<String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub command: Option<Vec<String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub positional: Option<Vec<String>>,
}

/// Replay data for one application instance. Values include only observed writes.
#[derive(Debug, Default, PartialEq)]
pub struct ReplayState {
    pub values: BTreeMap<String, Value>,
    /// Outstanding request IDs mapped to their task names.
    pub pending: BTreeMap<String, String>,
}

#[derive(Debug, PartialEq, Eq)]
pub enum ReplayError {
    WrongApplication,
    UnknownTask,
    InvalidSlot,
    DuplicateInvocation,
    ConcurrentUpdate,
    UnmatchedOutcome,
}

impl Application {
    /// Correlate one session's prevalidated events without contacting a provider.
    /// Validate schemas and resolve task contracts first. This does not authorize
    /// effects or establish that a failed request is safe to retry.
    pub fn replay(&self, trace: &[Interaction]) -> Result<ReplayState, ReplayError> {
        use std::collections::BTreeSet;
        let mut result = ReplayState::default();
        let mut seen = BTreeSet::new();
        let mut updating = BTreeSet::new();
        for interaction in trace {
            if interaction.app_id != self.app_id || interaction.revision != self.revision {
                return Err(ReplayError::WrongApplication);
            }
            let (task, request_id) = match &interaction.event {
                Event::Local { slot, value } => {
                    if !matches!(self.state.get(slot).map(|s| &s.owner), Some(Owner::Local)) {
                        return Err(ReplayError::InvalidSlot);
                    }
                    result.values.insert(slot.clone(), value.clone());
                    continue;
                }
                Event::Invoke {
                    task, request_id, ..
                }
                | Event::Return {
                    task, request_id, ..
                }
                | Event::Fail {
                    task, request_id, ..
                } => (task, request_id),
            };
            let binding = self.tasks.get(task).ok_or(ReplayError::UnknownTask)?;
            if let Some(slot) = &binding.updates {
                if !matches!(self.state.get(slot).map(|s| &s.owner), Some(Owner::Service)) {
                    return Err(ReplayError::InvalidSlot);
                }
            }
            if matches!(interaction.event, Event::Invoke { .. }) {
                if !seen.insert(request_id) {
                    return Err(ReplayError::DuplicateInvocation);
                }
                if let Some(slot) = &binding.updates {
                    if !updating.insert(slot) {
                        return Err(ReplayError::ConcurrentUpdate);
                    }
                }
                result.pending.insert(request_id.clone(), task.clone());
            } else {
                if result.pending.remove(request_id).as_ref() != Some(task) {
                    return Err(ReplayError::UnmatchedOutcome);
                }
                if let Some(slot) = &binding.updates {
                    updating.remove(slot);
                    if let Event::Return { value, .. } = &interaction.event {
                        result.values.insert(slot.clone(), value.clone());
                    }
                }
            }
        }
        Ok(result)
    }
}

impl WebSubject {
    /// Compare the configured fields of validated request arguments and a JSON
    /// response or SSE snapshot payload. Pass the snapshot data, not its frame.
    /// This checks equality only; callers still validate schemas and permissions.
    #[must_use]
    pub fn matches(&self, arguments: &Value, payload: &Value) -> bool {
        if self.input.is_empty() || self.output.is_empty() {
            return false;
        }
        matches!(
            (arguments.get(&self.input), payload.get(&self.output)),
            (Some(requested), Some(returned)) if requested == returned
        )
    }
}

impl WebRoute {
    /// Check a configured subject against a validated JSON response or decoded
    /// `{event, data}` frame. Only snapshots carry replacement state. Returns
    /// false for control frames and routes without a subject. This comparison
    /// does not validate schemas, status, permissions or stream lifetime.
    #[must_use]
    pub fn matches_subject(&self, arguments: &Value, response: &Value) -> bool {
        let Some(subject) = &self.subject else {
            return false;
        };
        match self.response {
            WebResponse::Json => subject.matches(arguments, response),
            WebResponse::SnapshotSse => {
                response.get("event").and_then(Value::as_str) == Some("snapshot")
                    && response
                        .get("data")
                        .is_some_and(|data| subject.matches(arguments, data))
            }
        }
    }
}
