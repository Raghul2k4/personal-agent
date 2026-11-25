use std::env;

use serde::{Deserialize, Serialize};

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ShellStatus {
    version: &'static str,
    mode: &'static str,
    bridge: &'static str,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct ChatRequestWire {
    message: String,
    conversation_id: Option<String>,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ChatResponseWire {
    pub reply: String,
    pub conversation_id: String,
}

fn bridge_base_url() -> String {
    env::var("AGENT_BASE_URL").unwrap_or_else(|_| "http://127.0.0.1:8787".to_string())
}

fn session_token() -> Result<String, String> {
    env::var("PERSONAL_AGENT_SESSION_TOKEN")
        .map_err(|_| "agent session token is not configured".to_string())
}

/// Reports the native shell state to the UI.
#[tauri::command]
fn get_status() -> ShellStatus {
    ShellStatus {
        version: env!("CARGO_PKG_VERSION"),
        mode: "companion",
        bridge: "not_connected",
    }
}

/// Sends a chat turn to the local Python bridge.
///
/// The token is held by the native process, never by the webview, and is sent
/// only to the loopback bridge over HTTPS-less local HTTP.
/// Implementation of the bridge call, kept separate from the command wrapper so
/// it can be exercised by an integration test.
pub async fn send_message_impl(
    message: String,
    conversation_id: Option<String>,
) -> Result<ChatResponseWire, String> {
    let token = session_token()?;
    let client = reqwest::Client::new();
    let response = client
        .post(format!("{}/chat", bridge_base_url()))
        .bearer_auth(token)
        .json(&ChatRequestWire {
            message,
            conversation_id,
        })
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;

    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }

    response
        .json::<ChatResponseWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn send_message(
    message: String,
    conversation_id: Option<String>,
) -> Result<ChatResponseWire, String> {
    send_message_impl(message, conversation_id).await
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![get_status, send_message])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
