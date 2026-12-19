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
