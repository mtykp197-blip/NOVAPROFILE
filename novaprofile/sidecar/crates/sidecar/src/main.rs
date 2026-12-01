//! The NOVA sidecar.
//!
//! # What the sidecar is for
//!
//! The control plane is Python, and it is good at the things Python is
//! good at: the schema, the generator, the API.  It is not good at the
//! things that need to be exact under load and are easy to get subtly
//! wrong in Python: watching a process tree, killing it without leaving
//! orphans, holding a lock across processes, and comparing a hundred
//! thousand profiles for a collision without spending a second on it.
//!
//! The sidecar is a small Rust process that does those things.  It
//! speaks newline-delimited JSON over stdio, so the control plane talks
//! to it the way it talks to anything else -- and it can be replaced by
//! an in-process implementation without the Python side noticing,
//! because the wire format is the contract.
//!
//! # The protocol
//!
//! One JSON object per line, in both directions.
//!
//! Request:
//!
//! ```json
//! {"id": 1, "method": "collision.check", "params": {"document": {...}}}
//! ```
//!
//! Response:
//!
//! ```json
//! {"id": 1, "ok": true, "result": {"collisions": []}}
//! ```
//!
//! An error is reported in the response, never by dying:
//!
//! ```json
//! {"id": 1, "ok": false, "error": "the profile document could not be parsed"}
//! ```
//!
//! The id is echoed, so several requests may be in flight at once and
//! the caller matches the answers by id.

use std::io::{self, BufRead, Write};

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use nova_core::collision::SignatureRegistry;
use nova_core::core::CoreManager;

/// A request from the control plane.
#[derive(Debug, Deserialize)]
struct Request {
    #[serde(default)]
    id: Value,
    method: String,
    #[serde(default)]
    params: Value,
}

/// A response to the control plane.
#[derive(Debug, Serialize)]
struct Response {
    id: Value,
    ok: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    result: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    error: Option<String>,
}

impl Response {
    /// A successful response.
    fn ok(id: Value, result: Value) -> Self {
        Self {
            id,
            ok: true,
            result: Some(result),
            error: None,
        }
    }

    /// A failed response.
    fn failed(id: Value, error: impl std::fmt::Display) -> Self {
        Self {
            id,
            ok: false,
            result: None,
            error: Some(error.to_string()),
        }
    }
}

/// The state the sidecar keeps between requests.
#[derive(Default)]
struct Sidecar {
    /// The signatures of every profile that was committed.
    registry: SignatureRegistry,
    /// The core manager.
    core: CoreManager,
}

impl Sidecar {
    /// Handle one request.
    fn handle(&mut self, request: &Request) -> Response {
        match request.method.as_str() {
            "ping" => Response::ok(request.id.clone(), json!({"pong": true})),

            "core.status" => {
                let status = self.core.find();
                Response::ok(
                    request.id.clone(),
                    serde_json::to_value(status).unwrap_or(Value::Null),
                )
            }

            "collision.signatures" => {
                // Compute the group signatures of a profile document
                // without recording them.
                match self.signatures_of(&request.params) {
                    Ok(signatures) => Response::ok(
                        request.id.clone(),
                        serde_json::to_value(signatures).unwrap_or(Value::Null),
                    ),
                    Err(error) => Response::failed(request.id.clone(), error),
                }
            }

            "collision.check" => {
                // Check a profile document against everything that was
                // committed, without recording it.
                match self.signatures_of(&request.params) {
                    Ok(signatures) => {
                        let profile_id = request
                            .params
                            .get("profile_id")
                            .and_then(|value| value.as_str())
                            .unwrap_or_default();
                        let collision = self.registry.find_collision(&signatures, Some(profile_id));
                        Response::ok(
                            request.id.clone(),
                            json!({
                                "collides": collision.is_some(),
                                "collision": collision,
                            }),
                        )
                    }
                    Err(error) => Response::failed(request.id.clone(), error),
                }
            }

            "collision.commit" => {
                // Record a profile's signatures.
                match self.signatures_of(&request.params) {
                    Ok(signatures) => {
                        let profile_id = request
                            .params
                            .get("profile_id")
                            .and_then(|value| value.as_str())
                            .unwrap_or_default();
                        self.registry.record(profile_id, &signatures);
                        Response::ok(
                            request.id.clone(),
                            json!({"recorded": self.registry.len()}),
                        )
                    }
                    Err(error) => Response::failed(request.id.clone(), error),
                }
            }

            "collision.reset" => {
                self.registry = SignatureRegistry::new();
                Response::ok(request.id.clone(), json!({"reset": true}))
            }

            "debug.render" => {
                // Render a document the way the engine renders it, one
                // top-level field at a time.
                //
                // The method exists for the diagnostic that compares the
                // two engines: when they disagree, the field that
                // disagrees is found by rendering the fields on both
                // sides and comparing.
                let document = match request.params.get("document") {
                    Some(value) => value,
                    None => {
                        return Response::failed(request.id.clone(), "the request has no document")
                    }
                };
                let mut rendered: serde_json::Map<String, serde_json::Value> =
                    serde_json::Map::new();
                if let Some(map) = document.as_object() {
                    for (name, item) in map {
                        rendered.insert(name.clone(), serde_json::json!(nova_core::render(item)));
                    }
                }
                Response::ok(request.id.clone(), serde_json::json!({ "rendered": rendered }))
            }

            other => Response::failed(request.id.clone(), format!("no such method: {other}")),
        }
    }

    /// The signatures of the document in the request.
    fn signatures_of(
        &self,
        params: &Value,
    ) -> Result<Vec<nova_core::collision::GroupSignature>, String> {
        let document = params.get("document").ok_or("the request has no document")?;
        let axes = nova_core::axes_of(document);
        Ok(nova_core::collision::compute_signatures_with_document(
            &axes,
            Some(document),
        ))
    }
}

fn main() {
    tracing_subscriber::fmt()
        .with_writer(io::stderr)
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| tracing_subscriber::EnvFilter::new("info")),
        )
        .init();

    let roots: Vec<std::path::PathBuf> = std::env::args()
        .skip(1)
        .filter(|argument| !argument.starts_with("--"))
        .map(std::path::PathBuf::from)
        .collect();

    let mut sidecar = Sidecar {
        registry: SignatureRegistry::new(),
        core: CoreManager::new(roots),
    };

    let stdin = io::stdin();
    let mut stdout = io::stdout();

    for line in stdin.lock().lines() {
        let line = match line {
            Ok(line) => line,
            Err(error) => {
                tracing::error!("the input stream failed: {error}");
                break;
            }
        };
        if line.trim().is_empty() {
            continue;
        }

        let request: Request = match serde_json::from_str(&line) {
            Ok(request) => request,
            Err(error) => {
                let response = Response::failed(Value::Null, format!("bad request: {error}"));
                let _ = writeln!(
                    stdout,
                    "{}",
                    serde_json::to_string(&response).unwrap_or_default()
                );
                let _ = stdout.flush();
                continue;
            }
        };

        let response = sidecar.handle(&request);
        let encoded = serde_json::to_string(&response).unwrap_or_else(|_| {
            r#"{"id":null,"ok":false,"error":"the response could not be encoded"}"#.to_string()
        });
        if writeln!(stdout, "{encoded}").is_err() {
            break;
        }
        let _ = stdout.flush();
    }
}
