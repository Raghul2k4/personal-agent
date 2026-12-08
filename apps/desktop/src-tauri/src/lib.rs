use std::env;
use std::net::{TcpStream, ToSocketAddrs};
use std::path::{Path, PathBuf};
use std::process::{Child, Command};
use std::sync::{Mutex, OnceLock};
use std::time::Duration;

use futures_util::StreamExt;
use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use tauri::{Emitter, Manager};
use tauri_plugin_global_shortcut::GlobalShortcutExt;
use uuid::Uuid;

/// Lifecycle handle for the bundled agent in production builds.
static AGENT_CHILD: Mutex<Option<Child>> = Mutex::new(None);
/// Session token for the agent spawned by the production shell. Dev builds use
/// the token exported by `scripts/dev.ps1` instead.
static SPAWNED_TOKEN: OnceLock<String> = OnceLock::new();

fn find_agent_exe(root: &Path, depth: usize) -> Option<PathBuf> {
    if depth == 0 {
        return None;
    }
    let entries = std::fs::read_dir(root).ok()?;
    for entry in entries.flatten() {
        let path = entry.path();
        if path.is_file() && path.file_name().and_then(|name| name.to_str()) == Some("agent.exe") {
            return Some(path);
        }
        if path.is_dir() {
            if let Some(found) = find_agent_exe(&path, depth - 1) {
                return Some(found);
            }
        }
    }
    None
}

/// Recycle a bridge left behind by a previous install. If another process owns
/// port 8787, the freshly spawned agent cannot bind and the UI would silently
/// talk to the old build with a token it does not recognise (401s / 404s).
fn free_stale_agent() {
    let netstat = Command::new("netstat")
        .args(["-ano", "-p", "tcp"])
        .output();
    let Ok(output) = netstat else { return };
    let text = String::from_utf8_lossy(&output.stdout);
    let mut pids = std::collections::HashSet::new();
    for line in text.lines() {
        if line.contains("127.0.0.1:8787") && line.contains("LISTENING") {
            if let Some(pid) = line.split_whitespace().last() {
                pids.insert(pid.to_string());
            }
        }
    }
    for pid in pids {
        let listing = Command::new("tasklist")
            .args(["/FI", &format!("PID eq {pid}"), "/FO", "CSV", "/NH"])
            .output();
        let Ok(listing) = listing else { continue };
        let name = String::from_utf8_lossy(&listing.stdout).to_lowercase();
        // Port 8787 is this app's private bridge. Reclaim it from a bundled
        // agent left by an older install or a dev `python -m personal_agent`
        // process; never touch an unrelated application.
        if name.contains("agent.exe")
          || name.contains("\"python.exe\"")
          || name.contains("\"pythonw.exe\"")
        {
            let _ = Command::new("taskkill")
                .args(["/PID", &pid, "/F"])
                .output();
        }
    }
}

fn spawn_bundled_agent(app: &tauri::App) -> Result<String, String> {
    let resource_dir = app.path().resource_dir().map_err(|e| e.to_string())?;
    let mut roots = vec![resource_dir.clone()];
    if let Some(parent) = resource_dir.parent() {
        roots.push(parent.to_path_buf());
    }
    let executable = roots
        .iter()
        .find_map(|root| find_agent_exe(root, 5))
        .ok_or_else(|| format!("bundled agent.exe not found under {:?}", roots))?;

    let data_dir = app.path().app_data_dir().map_err(|e| e.to_string())?;
    std::fs::create_dir_all(&data_dir).map_err(|e| e.to_string())?;
    free_stale_agent();
    let token = Uuid::new_v4().simple().to_string();
    // The shell's own Tauri commands must authenticate with the same token it
    // gives the child agent, otherwise every command fails in the installed app.
    let _ = SPAWNED_TOKEN.set(token.clone());
    let child = Command::new(&executable)
        .env("PERSONAL_AGENT_SESSION_TOKEN", token)
        .env("AGENT_DB_PATH", data_dir.join("agent.db"))
        .env("AGENT_CONFIG_DIR", &data_dir)
        .env("AGENT_HOST", "127.0.0.1")
        .env("AGENT_PORT", "8787")
        .spawn()
        .map_err(|e| e.to_string())?;
    *AGENT_CHILD
        .lock()
        .map_err(|_| "agent process lock poisoned".to_string())? = Some(child);

    // Wait for the child to bind its loopback port. Without this the webview
    // fires chat/history/task commands before the bridge exists and shows a
    // permanent "agent bridge unavailable" error.
    let address = "127.0.0.1:8787".to_socket_addrs().ok().and_then(|mut a| a.next());
    if let Some(socket) = address {
        let deadline = std::time::Instant::now() + Duration::from_secs(20);
        while std::time::Instant::now() < deadline {
            if TcpStream::connect_timeout(&socket, Duration::from_millis(250)).is_ok() {
                break;
            }
            std::thread::sleep(Duration::from_millis(200));
        }
    }
    Ok(format!("spawned {:?}", executable))
}

#[tauri::command]
fn set_companion_preset(app: tauri::AppHandle, preset: String) -> Result<(), String> {
    app.emit_to("companion", "companion-preset", preset)
        .map_err(|error| error.to_string())
}

#[tauri::command]
fn set_companion_visible(app: tauri::AppHandle, visible: bool) -> Result<(), String> {
    let window = app
        .get_webview_window("companion")
        .ok_or_else(|| "companion window not found".to_string())?;
    if visible {
        window.show().map_err(|error| error.to_string())?;
        window.set_focus().map_err(|error| error.to_string())?;
    } else {
        window.hide().map_err(|error| error.to_string())?;
    }
    Ok(())
}

#[tauri::command]
fn notify(app: tauri::AppHandle, title: String, body: String) -> Result<(), String> {
    use tauri_plugin_notification::NotificationExt;
    app.notification()
        .builder()
        .title(&title)
        .body(&body)
        .show()
        .map_err(|error| error.to_string())
}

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
    #[serde(default)]
    seamless: bool,
    #[serde(default)]
    fast: bool,
    #[serde(default)]
    plan_steps: Vec<String>,
    #[serde(default)]
    resume_task_id: Option<String>,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ChatResponseWire {
    pub reply: String,
    pub conversation_id: String,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ConversationWire {
    pub id: String,
    pub title: String,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MessageWire {
    pub id: i64,
    pub conversation_id: String,
    pub role: String,
    pub content: String,
    pub created_at: String,
}

fn bridge_base_url() -> String {
    env::var("AGENT_BASE_URL").unwrap_or_else(|_| "http://127.0.0.1:8787".to_string())
}

fn session_token() -> Result<String, String> {
    if let Some(token) = SPAWNED_TOKEN.get() {
        return Ok(token.clone());
    }
    env::var("PERSONAL_AGENT_SESSION_TOKEN")
        .map_err(|_| "agent session token is not configured".to_string())
}

async fn api_request<T: DeserializeOwned>(
    method: reqwest::Method,
    path: &str,
    body: Option<Value>,
) -> Result<T, String> {
    let token = session_token()?;
    let client = reqwest::Client::new();
    let mut request = client
        .request(method, format!("{}{}", bridge_base_url(), path))
        .bearer_auth(token);
    if let Some(payload) = body {
        request = request.json(&payload);
    }
    let response = request
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<T>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

fn bridge_address() -> String {
    let base = env::var("AGENT_BASE_URL").unwrap_or_else(|_| "http://127.0.0.1:8787".into());
    let authority = base
        .split_once("://")
        .map(|(_, rest)| rest)
        .unwrap_or(base.as_str())
        .split('/')
        .next()
        .unwrap_or("127.0.0.1:8787");
    if authority.contains(':') {
        authority.to_string()
    } else {
        format!("{authority}:80")
    }
}

/// Reports the native shell state, including whether the local bridge is up.
#[tauri::command]
fn get_status() -> ShellStatus {
    let address = bridge_address();
    let reachable = address
        .to_socket_addrs()
        .ok()
        .and_then(|mut addresses| addresses.next())
        .and_then(|socket| TcpStream::connect_timeout(&socket, Duration::from_millis(300)).ok())
        .is_some();
    ShellStatus {
        version: env!("CARGO_PKG_VERSION"),
        mode: "companion",
        bridge: if reachable { "connected" } else { "not_connected" },
    }
}

fn handle_frame(
    payload: &str,
    reply: &mut String,
    conversation_id: &mut Option<String>,
) -> Result<(), String> {
    let value: Value =
        serde_json::from_str(payload).map_err(|error| format!("invalid agent event: {error}"))?;
    if let Some(id) = value.get("conversationId").and_then(Value::as_str) {
        *conversation_id = Some(id.to_string());
    }
    match value.get("type").and_then(Value::as_str) {
        Some("delta") => {
            if let Some(text) = value.get("text").and_then(Value::as_str) {
                reply.push_str(text);
            }
        }
        Some("error") => {
            let message = value
                .get("message")
                .and_then(Value::as_str)
                .unwrap_or("unknown agent error");
            return Err(message.to_string());
        }
        _ => {}
    }
    Ok(())
}

/// Streams a chat turn from the local bridge.
///
/// Every SSE payload is forwarded to `on_event` so the UI can render tokens as
/// they arrive. The aggregated reply is returned when the stream completes.
pub async fn send_message_impl<F>(
    message: String,
    conversation_id: Option<String>,
    seamless: bool,
    fast: bool,
    plan_steps: Vec<String>,
    resume_task_id: Option<String>,
    mut on_event: F,
) -> Result<ChatResponseWire, String>
where
    F: FnMut(String),
{
    let token = session_token()?;
    let response = reqwest::Client::new()
        .post(format!("{}/chat/stream", bridge_base_url()))
        .bearer_auth(token)
        .json(&ChatRequestWire {
            message,
            conversation_id: conversation_id.clone(),
            seamless,
            fast,
            plan_steps,
            resume_task_id,
        })
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;

    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }

    let mut stream = response.bytes_stream();
    let mut buffer: Vec<u8> = Vec::new();
    let mut reply = String::new();
    let mut resolved_id = conversation_id;

    while let Some(chunk) = stream.next().await {
        let chunk = chunk.map_err(|error| format!("stream failed: {error}"))?;
        buffer.extend_from_slice(&chunk);

        while let Some(position) = buffer.windows(2).position(|window| window == b"\n\n") {
            let frame: Vec<u8> = buffer.drain(..position + 2).collect();
            let frame = String::from_utf8_lossy(&frame);
            let Some(line) = frame.lines().find(|line| line.starts_with("data:")) else {
                continue;
            };
            let payload = line.trim_start_matches("data:").trim().to_string();
            on_event(payload.clone());
            handle_frame(&payload, &mut reply, &mut resolved_id)?;
        }
    }

    Ok(ChatResponseWire {
        reply,
        conversation_id: resolved_id.unwrap_or_else(|| "default".to_string()),
    })
}

#[tauri::command]
async fn send_message(
    app: tauri::AppHandle,
    message: String,
    conversation_id: Option<String>,
    seamless: Option<bool>,
    fast: Option<bool>,
    plan_steps: Option<Vec<String>>,
    resume_task_id: Option<String>,
) -> Result<ChatResponseWire, String> {
    send_message_impl(
        message,
        conversation_id,
        seamless.unwrap_or(false),
        fast.unwrap_or(false),
        plan_steps.unwrap_or_default(),
        resume_task_id,
        |event| {
            let _ = app.emit("chat-event", event);
        },
    )
    .await
}

pub async fn list_conversations_impl() -> Result<Vec<ConversationWire>, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .get(format!("{}/conversations", bridge_base_url()))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<Vec<ConversationWire>>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

pub async fn get_messages_impl(
    conversation_id: String,
) -> Result<Vec<MessageWire>, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .get(format!(
            "{}/conversations/{}/messages",
            bridge_base_url(),
            conversation_id
        ))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<Vec<MessageWire>>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn list_conversations() -> Result<Vec<ConversationWire>, String> {
    list_conversations_impl().await
}

#[tauri::command]
async fn get_conversation_messages(
    conversation_id: String,
) -> Result<Vec<MessageWire>, String> {
    get_messages_impl(conversation_id).await
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TaskWire {
    pub id: String,
    pub description: String,
    pub status: String,
    pub mode: String,
    pub created_at: String,
    pub updated_at: String,
    pub result: Option<String>,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TaskStepWire {
    pub id: i64,
    pub task_id: String,
    pub title: String,
    pub status: String,
    pub detail: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TaskDetailWire {
    pub id: String,
    pub description: String,
    pub status: String,
    pub mode: String,
    pub created_at: String,
    pub updated_at: String,
    pub result: Option<String>,
    pub steps: Vec<TaskStepWire>,
}

pub async fn list_tasks_impl() -> Result<Vec<TaskWire>, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .get(format!("{}/tasks", bridge_base_url()))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<Vec<TaskWire>>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

pub async fn get_task_impl(task_id: String) -> Result<TaskDetailWire, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .get(format!("{}/tasks/{}", bridge_base_url(), task_id))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<TaskDetailWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

pub async fn cancel_task_impl(task_id: String) -> Result<(), String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .post(format!("{}/tasks/{}/cancel", bridge_base_url(), task_id))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    Ok(())
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AutomationWire {
    pub id: String,
    pub name: String,
    pub trigger_kind: String,
    pub trigger_value: String,
    pub action_kind: String,
    pub action_value: String,
    pub enabled: bool,
    pub status: String,
    pub next_run_at: Option<String>,
    pub last_run_at: Option<String>,
    pub max_retries: i64,
    pub created_at: String,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AutomationRunWire {
    pub id: String,
    pub automation_id: String,
    pub status: String,
    pub attempt: i64,
    pub result: Option<String>,
    pub error: Option<String>,
    pub started_at: String,
    pub finished_at: Option<String>,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct NotificationWire {
    pub id: String,
    pub kind: String,
    pub title: String,
    pub body: String,
    pub dedupe_key: String,
    pub created_at: String,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MobileDeviceWire {
    pub id: String,
    pub name: String,
    pub paired_at: String,
    pub last_seen_at: String,
}

#[tauri::command]
async fn get_pair_code() -> Result<serde_json::Value, String> {
    api_request(reqwest::Method::GET, "/mobile/pair-code", None).await
}

#[tauri::command]
async fn list_mobile_devices() -> Result<Vec<MobileDeviceWire>, String> {
    api_request(reqwest::Method::GET, "/mobile/devices", None).await
}

#[tauri::command]
async fn list_automations() -> Result<Vec<AutomationWire>, String> {
    api_request(reqwest::Method::GET, "/automations", None).await
}

#[tauri::command]
async fn create_automation(
    name: String,
    trigger_kind: String,
    trigger_value: String,
    action_kind: String,
    action_value: String,
) -> Result<AutomationWire, String> {
    api_request(
        reqwest::Method::POST,
        "/automations",
        Some(serde_json::json!({
            "name": name,
            "trigger_kind": trigger_kind,
            "trigger_value": trigger_value,
            "action_kind": action_kind,
            "action_value": action_value,
        })),
    )
    .await
}

#[tauri::command]
async fn update_automation(
    automation_id: String,
    enabled: Option<bool>,
    status: Option<String>,
) -> Result<AutomationWire, String> {
    api_request(
        reqwest::Method::PATCH,
        &format!("/automations/{automation_id}"),
        Some(serde_json::json!({"enabled": enabled, "status": status})),
    )
    .await
}

#[tauri::command]
async fn delete_automation(automation_id: String) -> Result<(), String> {
    api_request::<Value>(
        reqwest::Method::DELETE,
        &format!("/automations/{automation_id}"),
        None,
    )
    .await
    .map(|_| ())
}

#[tauri::command]
async fn run_automation(automation_id: String) -> Result<String, String> {
    let payload: Value = api_request(
        reqwest::Method::POST,
        &format!("/automations/{automation_id}/run"),
        None,
    )
    .await?;
    Ok(payload["result"].as_str().unwrap_or("").to_string())
}

#[tauri::command]
async fn list_automation_runs() -> Result<Vec<AutomationRunWire>, String> {
    api_request(reqwest::Method::GET, "/automation-runs", None).await
}

#[tauri::command]
async fn list_notifications() -> Result<Vec<NotificationWire>, String> {
    api_request(reqwest::Method::GET, "/notifications", None).await
}

#[tauri::command]
async fn delete_notification(notification_id: String) -> Result<(), String> {
    api_request::<Value>(
        reqwest::Method::DELETE,
        &format!("/notifications/{notification_id}"),
        None,
    )
    .await
    .map(|_| ())
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct CalendarWire {
    pub id: String,
    pub title: String,
    pub start_at: String,
    pub end_at: String,
    pub source: String,
    pub created_at: String,
}

pub async fn list_calendar_events_impl() -> Result<Vec<CalendarWire>, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .get(format!("{}/calendar/events", bridge_base_url()))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<Vec<CalendarWire>>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn list_calendar_events() -> Result<Vec<CalendarWire>, String> {
    list_calendar_events_impl().await
}

#[tauri::command]
async fn get_calendar_mode() -> Result<String, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .get(format!("{}/calendar/mode", bridge_base_url()))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    let payload: serde_json::Value = response
        .json()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))?;
    Ok(payload["mode"].as_str().unwrap_or("suggest").to_string())
}

#[tauri::command]
async fn set_calendar_mode(mode: String) -> Result<String, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .patch(format!("{}/calendar/mode", bridge_base_url()))
        .bearer_auth(token)
        .json(&serde_json::json!({"mode": mode}))
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    let payload: serde_json::Value = response
        .json()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))?;
    Ok(payload["mode"].as_str().unwrap_or("suggest").to_string())
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MCPServerWire {
    pub id: String,
    pub name: String,
    pub command: String,
    pub args: Vec<String>,
    pub cwd: Option<String>,
    pub status: String,
    pub last_error: Option<String>,
    pub created_at: String,
    #[serde(default = "default_transport")]
    pub transport: String,
    #[serde(default)]
    pub url: Option<String>,
    #[serde(default)]
    pub has_token: bool,
    #[serde(default)]
    pub last_connected_at: Option<String>,
    #[serde(default)]
    pub tool_count: i64,
    #[serde(default = "default_auth_mode")]
    pub auth_mode: String,
}

fn default_auth_mode() -> String {
    "bearer".to_string()
}

fn default_transport() -> String {
    "stdio".to_string()
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MCPToolWire {
    pub id: String,
    pub server_id: String,
    pub name: String,
    pub external_name: String,
    pub description: String,
    pub enabled: bool,
    #[serde(default = "default_permission")]
    pub permission: String,
}

fn default_permission() -> String {
    "execute".to_string()
}

pub async fn list_mcp_servers_impl() -> Result<Vec<MCPServerWire>, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .get(format!("{}/mcp/servers", bridge_base_url()))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<Vec<MCPServerWire>>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

pub async fn list_mcp_tools_impl() -> Result<Vec<MCPToolWire>, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .get(format!("{}/mcp/tools", bridge_base_url()))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<Vec<MCPToolWire>>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn list_mcp_servers() -> Result<Vec<MCPServerWire>, String> {
    list_mcp_servers_impl().await
}

#[tauri::command]
async fn list_mcp_tools() -> Result<Vec<MCPToolWire>, String> {
    list_mcp_tools_impl().await
}

#[tauri::command]
async fn add_mcp_server(
    name: String,
    command: String,
    args: String,
    transport: Option<String>,
    url: Option<String>,
    token: Option<String>,
) -> Result<MCPServerWire, String> {
    let token_header = session_token()?;
    let parsed: Vec<String> = serde_json::from_str(&args)
        .map_err(|error| format!("invalid args: {error}"))?;
    let response = reqwest::Client::new()
        .post(format!("{}/mcp/servers", bridge_base_url()))
        .bearer_auth(token_header)
        .json(&serde_json::json!({
            "name": name,
            "command": command,
            "args": parsed,
            "transport": transport.unwrap_or_else(|| "stdio".to_string()),
            "url": url,
            "token": token,
        }))
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<MCPServerWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn remove_mcp_server(server_id: String) -> Result<(), String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .delete(format!("{}/mcp/servers/{}", bridge_base_url(), server_id))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    Ok(())
}

#[tauri::command]
async fn test_mcp_server(server_id: String) -> Result<MCPServerWire, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .post(format!("{}/mcp/servers/{}/test", bridge_base_url(), server_id))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<MCPServerWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn reconnect_mcp_server(server_id: String) -> Result<MCPServerWire, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .post(format!("{}/mcp/servers/{}/reconnect", bridge_base_url(), server_id))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<MCPServerWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn check_mcp_server(server_id: String) -> Result<MCPServerWire, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .post(format!("{}/mcp/servers/{}/check", bridge_base_url(), server_id))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<MCPServerWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn disconnect_mcp_server(server_id: String) -> Result<(), String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .post(format!("{}/mcp/servers/{}/disconnect", bridge_base_url(), server_id))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    Ok(())
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MCPOAuthStartWire {
    pub authorization_url: String,
    pub state: String,
    pub redirect_uri: String,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MCPOAuthFinishWire {
    pub expires_in: Option<i64>,
    pub scope: Option<String>,
    pub has_refresh_token: bool,
}

async fn mcp_oauth_action(
    server_id: &str,
    action: &str,
) -> Result<reqwest::Response, String> {
    let token = session_token()?;
    reqwest::Client::new()
        .post(format!(
            "{}/mcp/servers/{}/oauth/{}",
            bridge_base_url(),
            server_id,
            action
        ))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))
}

#[tauri::command]
async fn start_mcp_oauth(server_id: String) -> Result<MCPOAuthStartWire, String> {
    let response = mcp_oauth_action(&server_id, "start").await?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<MCPOAuthStartWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn finish_mcp_oauth(server_id: String) -> Result<MCPOAuthFinishWire, String> {
    let response = mcp_oauth_action(&server_id, "finish").await?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<MCPOAuthFinishWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn cancel_mcp_oauth(server_id: String) -> Result<(), String> {
    let response = mcp_oauth_action(&server_id, "cancel").await?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    Ok(())
}

#[tauri::command]
async fn set_mcp_tool(
    tool_id: String,
    enabled: Option<bool>,
    permission: Option<String>,
) -> Result<(), String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .patch(format!("{}/mcp/tools/{}", bridge_base_url(), tool_id))
        .bearer_auth(token)
        .json(&serde_json::json!({"enabled": enabled, "permission": permission}))
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    Ok(())
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MonitoringWire {
    pub cpu: bool,
    pub memory: bool,
    pub disk: bool,
    pub battery: bool,
    pub network: bool,
}

pub async fn get_monitoring_impl() -> Result<MonitoringWire, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .get(format!("{}/monitoring", bridge_base_url()))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<MonitoringWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

pub async fn set_monitoring_impl(
    metric: String,
    enabled: bool,
) -> Result<MonitoringWire, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .patch(format!("{}/monitoring", bridge_base_url()))
        .bearer_auth(token)
        .json(&serde_json::json!({ metric: enabled }))
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<MonitoringWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn get_monitoring() -> Result<MonitoringWire, String> {
    get_monitoring_impl().await
}

#[tauri::command]
async fn set_monitoring(metric: String, enabled: bool) -> Result<MonitoringWire, String> {
    set_monitoring_impl(metric, enabled).await
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SettingsWire {
    pub model: String,
    pub provider: String,
    pub base_url: String,
    pub has_api_key: bool,
}

pub async fn get_settings_impl() -> Result<SettingsWire, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .get(format!("{}/settings", bridge_base_url()))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<SettingsWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

pub async fn set_kilo_key_impl(key: String) -> Result<SettingsWire, String> {
    if key.trim().is_empty() {
        return Err("API key cannot be empty".to_string());
    }
    let token = session_token()?;
    let response = reqwest::Client::new()
        .post(format!("{}/settings/kilo-key", bridge_base_url()))
        .bearer_auth(token)
        .json(&serde_json::json!({ "key": key }))
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<SettingsWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn get_settings() -> Result<SettingsWire, String> {
    get_settings_impl().await
}

#[tauri::command]
async fn set_kilo_key(key: String) -> Result<SettingsWire, String> {
    set_kilo_key_impl(key).await
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct GoogleConnectorWire {
    pub connected: bool,
    pub client_id_configured: bool,
    pub client_secret_configured: bool,
    pub email: String,
    pub scopes: Vec<String>,
    pub expires_at: Option<f64>,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct GoogleConnectWire {
    pub state: String,
    pub auth_url: String,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct PersonalityWire {
    pub name: String,
    pub tone: String,
    pub verbosity: String,
    pub boundaries: String,
    pub instructions: String,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct VoiceStatusWire {
    pub stt_available: bool,
    pub tts_engine: String,
}

pub async fn get_voice_status_impl() -> Result<VoiceStatusWire, String> {
    api_request::<VoiceStatusWire>(reqwest::Method::GET, "/voice/status", None).await
}

#[tauri::command]
async fn get_voice_status() -> Result<VoiceStatusWire, String> {
    get_voice_status_impl().await
}

#[tauri::command]
async fn transcribe_audio(audio: String, extension: String) -> Result<String, String> {
    #[derive(Deserialize)]
    struct Reply {
        text: String,
    }
    let token = session_token()?;
    reqwest::Client::new()
        .post(format!("{}/voice/transcribe", bridge_base_url()))
        .bearer_auth(token)
        .json(&serde_json::json!({ "audio": audio, "extension": extension }))
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?
        .json::<Reply>()
        .await
        .map(|reply| reply.text)
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn synthesize_speech(text: String) -> Result<String, String> {
    use base64::Engine;
    let token = session_token()?;
    let bytes = reqwest::Client::new()
        .post(format!("{}/voice/synthesize", bridge_base_url()))
        .bearer_auth(token)
        .json(&serde_json::json!({ "text": text }))
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?
        .bytes()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))?;
    Ok(base64::engine::general_purpose::STANDARD.encode(bytes))
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct LocalModelWire {
    pub enabled: bool,
    pub base_url: String,
    pub conversation: String,
    pub planning: String,
    pub coding: String,
    pub vision: String,
    pub stt: String,
    pub tts: String,
}

pub async fn get_local_model_impl() -> Result<LocalModelWire, String> {
    api_request::<LocalModelWire>(reqwest::Method::GET, "/settings/local-model", None).await
}

pub async fn set_local_model_impl(value: LocalModelWire) -> Result<LocalModelWire, String> {
    let token = session_token()?;
    reqwest::Client::new()
        .put(format!("{}/settings/local-model", bridge_base_url()))
        .bearer_auth(token)
        .json(&value)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?
        .json::<LocalModelWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AgentControlWire {
    pub paused: bool,
    #[serde(default)]
    pub reason: String,
    #[serde(default)]
    pub updated_at: Option<String>,
}

pub async fn get_agent_control_impl() -> Result<AgentControlWire, String> {
    api_request::<AgentControlWire>(reqwest::Method::GET, "/agent/control", None).await
}

pub async fn set_agent_control_impl(paused: bool, reason: Option<String>) -> Result<AgentControlWire, String> {
    let token = session_token()?;
    let body = serde_json::json!({ "paused": paused, "reason": reason.clone().unwrap_or_default() });
    let response = reqwest::Client::new()
        .post(format!("{}/agent/control", bridge_base_url()))
        .bearer_auth(token)
        .json(&body)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<AgentControlWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn get_agent_control() -> Result<AgentControlWire, String> {
    get_agent_control_impl().await
}

#[tauri::command]
async fn set_agent_control(paused: bool, reason: Option<String>) -> Result<AgentControlWire, String> {
    set_agent_control_impl(paused, reason).await
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ClarifyingQuestionWire {
    pub id: String,
    pub question: String,
    #[serde(default)]
    pub why: String,
    #[serde(default)]
    pub suggested_answers: Vec<String>,
    #[serde(default = "default_true")]
    pub allow_freeform: bool,
    #[serde(default = "default_true")]
    pub skippable: bool,
}

fn default_true() -> bool {
    true
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ClarifyResultWire {
    #[serde(default)]
    pub questions: Vec<ClarifyingQuestionWire>,
    #[serde(default)]
    pub notes: String,
    #[serde(default)]
    pub honest_fallback: bool,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AnsweredQuestionWire {
    #[serde(default)]
    pub question_id: String,
    #[serde(default)]
    pub question: String,
    #[serde(default)]
    pub answer: String,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ImprovedPromptWire {
    pub original: String,
    pub improved_prompt: String,
    #[serde(default)]
    pub assumptions: Vec<String>,
    #[serde(default)]
    pub open_questions: Vec<String>,
    #[serde(default)]
    pub changes: Vec<String>,
    #[serde(default)]
    pub preserved: Vec<String>,
    #[serde(default)]
    pub answered: Vec<AnsweredQuestionWire>,
    #[serde(default)]
    pub honest_fallback: bool,
}

pub async fn prompt_improver_questions_impl(prompt: String) -> Result<ClarifyResultWire, String> {
    api_request::<ClarifyResultWire>(
        reqwest::Method::POST,
        "/prompt-improver/questions",
        Some(serde_json::json!({ "prompt": prompt })),
    )
    .await
}

pub async fn prompt_improver_improve_impl(
    prompt: String,
    answers: Vec<AnsweredQuestionWire>,
) -> Result<ImprovedPromptWire, String> {
    api_request::<ImprovedPromptWire>(
        reqwest::Method::POST,
        "/prompt-improver/improve",
        Some(serde_json::json!({ "prompt": prompt, "answers": answers })),
    )
    .await
}

#[tauri::command]
async fn prompt_improver_questions(prompt: String) -> Result<ClarifyResultWire, String> {
    prompt_improver_questions_impl(prompt).await
}

#[tauri::command]
async fn prompt_improver_improve(
    prompt: String,
    answers: Vec<AnsweredQuestionWire>,
) -> Result<ImprovedPromptWire, String> {
    prompt_improver_improve_impl(prompt, answers).await
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct JobStepWire {
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub status: String,
    #[serde(default)]
    pub detail: String,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct JobWire {
    #[serde(default)]
    pub id: String,
    #[serde(default)]
    pub goal: String,
    #[serde(default)]
    pub workspace: String,
    #[serde(default)]
    pub status: String,
    #[serde(default)]
    pub template: String,
    #[serde(default)]
    pub steps: Vec<JobStepWire>,
    #[serde(default)]
    pub max_steps: i64,
    #[serde(default)]
    pub deadline_minutes: i64,
    #[serde(default)]
    pub detail: String,
    #[serde(default)]
    pub report_path: Option<String>,
    #[serde(default)]
    pub created_at: String,
    #[serde(default)]
    pub updated_at: String,
    #[serde(default)]
    pub started_at: Option<String>,
    #[serde(default)]
    pub finished_at: Option<String>,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct JobTemplateWire {
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub label: String,
    #[serde(default)]
    pub goal: String,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct CreateJobWire {
    pub goal: String,
    #[serde(default)]
    pub workspace: String,
    #[serde(default)]
    pub max_steps: i64,
    #[serde(default)]
    pub deadline_minutes: i64,
    #[serde(default)]
    pub template: String,
}

pub async fn list_jobs_impl() -> Result<Vec<JobWire>, String> {
    api_request::<Vec<JobWire>>(reqwest::Method::GET, "/jobs", None).await
}

pub async fn list_job_templates_impl() -> Result<Vec<JobTemplateWire>, String> {
    api_request::<Vec<JobTemplateWire>>(reqwest::Method::GET, "/jobs/templates", None).await
}

pub async fn create_job_impl(value: CreateJobWire) -> Result<JobWire, String> {
    api_request::<JobWire>(
        reqwest::Method::POST,
        "/jobs",
        Some(serde_json::json!({
            "goal": value.goal,
            "workspace": value.workspace,
            "maxSteps": value.max_steps,
            "deadlineMinutes": value.deadline_minutes,
            "template": value.template,
        })),
    )
    .await
}

pub async fn job_action_impl(action: &str, job_id: &str) -> Result<JobWire, String> {
    api_request::<JobWire>(
        reqwest::Method::POST,
        &format!("/jobs/{job_id}/{action}"),
        None,
    )
    .await
}

#[tauri::command]
async fn list_jobs() -> Result<Vec<JobWire>, String> {
    list_jobs_impl().await
}

#[tauri::command]
async fn list_job_templates() -> Result<Vec<JobTemplateWire>, String> {
    list_job_templates_impl().await
}

#[tauri::command]
async fn create_job(value: CreateJobWire) -> Result<JobWire, String> {
    create_job_impl(value).await
}

#[tauri::command]
async fn approve_job(job_id: String) -> Result<JobWire, String> {
    job_action_impl("approve", &job_id).await
}

#[tauri::command]
async fn pause_job(job_id: String) -> Result<JobWire, String> {
    job_action_impl("pause", &job_id).await
}

#[tauri::command]
async fn resume_job(job_id: String) -> Result<JobWire, String> {
    job_action_impl("resume", &job_id).await
}

#[tauri::command]
async fn cancel_job(job_id: String) -> Result<JobWire, String> {
    job_action_impl("cancel", &job_id).await
}

#[tauri::command]
async fn get_local_model() -> Result<LocalModelWire, String> {
    get_local_model_impl().await
}

#[tauri::command]
async fn set_local_model(value: LocalModelWire) -> Result<LocalModelWire, String> {
    set_local_model_impl(value).await
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ModelCatalogWire {
    pub name: String,
    pub label: String,
    pub kind: String,
    pub size_b: f64,
    pub mobile_ok: bool,
    pub description: String,
    pub ollama: bool,
    pub installed: bool,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ModelActionWire {
    pub ok: bool,
    pub message: String,
}

#[tauri::command]
async fn list_model_catalog() -> Result<Vec<ModelCatalogWire>, String> {
    api_request::<Vec<ModelCatalogWire>>(reqwest::Method::GET, "/models/catalog", None).await
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PullJobWire {
    pub ok: bool,
    pub job_id: Option<String>,
    pub message: String,
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PullStatusWire {
    pub ok: bool,
    pub state: String,
    pub name: Option<String>,
    pub status: Option<String>,
    pub percent: Option<f64>,
    pub completed: Option<u64>,
    pub total: Option<u64>,
    pub rate_bps: Option<f64>,
    pub position: Option<u32>,
    pub message: String,
}

#[tauri::command]
async fn start_model_pull(name: String) -> Result<PullJobWire, String> {
    api_request::<PullJobWire>(
        reqwest::Method::POST,
        "/models/pull/start",
        Some(serde_json::json!({ "name": name })),
    )
    .await
}

#[tauri::command]
async fn get_model_pull_status(job_id: String) -> Result<PullStatusWire, String> {
    api_request::<PullStatusWire>(
        reqwest::Method::GET,
        &format!("/models/pull/status/{job_id}"),
        None,
    )
    .await
}

#[tauri::command]
async fn pull_model(name: String) -> Result<ModelActionWire, String> {
    let token = session_token()?;
    reqwest::Client::new()
        .post(format!("{}/models/pull", bridge_base_url()))
        .bearer_auth(token)
        .json(&serde_json::json!({ "name": name }))
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?
        .json::<ModelActionWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn remove_model(name: String) -> Result<ModelActionWire, String> {
    let token = session_token()?;
    reqwest::Client::new()
        .delete(format!("{}/models/{}", bridge_base_url(), name))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?
        .json::<ModelActionWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct DesktopContextWire {
    pub window_title: String,
    pub clipboard_text: String,
    pub selected_text: String,
}

pub async fn get_desktop_context_impl() -> Result<DesktopContextWire, String> {
    api_request::<DesktopContextWire>(
        reqwest::Method::GET,
        "/desktop/context",
        None,
    )
    .await
}

#[tauri::command]
async fn get_desktop_context() -> Result<DesktopContextWire, String> {
    get_desktop_context_impl().await
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RootsWire {
    pub allowed_roots: Vec<String>,
    pub excluded_paths: Vec<String>,
}

pub async fn get_roots_impl() -> Result<RootsWire, String> {
    api_request::<RootsWire>(reqwest::Method::GET, "/settings/roots", None).await
}

pub async fn set_roots_impl(value: RootsWire) -> Result<RootsWire, String> {
    let token = session_token()?;
    reqwest::Client::new()
        .put(format!("{}/settings/roots", bridge_base_url()))
        .bearer_auth(token)
        .json(&value)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?
        .json::<RootsWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn resume_task(task_id: String) -> Result<(), String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .post(format!("{}/tasks/{}/resume", bridge_base_url(), task_id))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    Ok(())
}

#[tauri::command]
async fn get_roots() -> Result<RootsWire, String> {
    get_roots_impl().await
}

#[tauri::command]
async fn set_roots(value: RootsWire) -> Result<RootsWire, String> {
    set_roots_impl(value).await
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct CompanionWire {
    pub checkins_enabled: bool,
    pub checkin_minutes: i64,
    pub checkin_prompt: String,
    pub proactive_notifications: bool,
    #[serde(default)]
    pub presence_enabled: bool,
    #[serde(default = "default_sass")]
    pub sass: String,
    #[serde(default = "default_preset")]
    pub presence_preset: String,
}

fn default_sass() -> String {
    "playful".to_string()
}

fn default_preset() -> String {
    "blob".to_string()
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AutonomyRuleWire {
    pub id: String,
    pub tool: String,
    pub action_class: String,
    pub effect: String,
    #[serde(default)]
    pub note: String,
}

#[tauri::command]
async fn get_autonomy_rules() -> Result<Vec<AutonomyRuleWire>, String> {
    api_request::<Vec<AutonomyRuleWire>>(
        reqwest::Method::GET,
        "/settings/autonomy-rules",
        None,
    )
    .await
}

#[tauri::command]
async fn set_autonomy_rules(
    rules: Vec<AutonomyRuleWire>,
) -> Result<Vec<AutonomyRuleWire>, String> {
    api_request::<Vec<AutonomyRuleWire>>(
        reqwest::Method::PUT,
        "/settings/autonomy-rules",
        Some(serde_json::json!({ "rules": rules })),
    )
    .await
}

pub async fn get_companion_impl() -> Result<CompanionWire, String> {
    api_request::<CompanionWire>(reqwest::Method::GET, "/settings/companion", None).await
}

pub async fn set_companion_impl(value: CompanionWire) -> Result<CompanionWire, String> {
    let token = session_token()?;
    reqwest::Client::new()
        .put(format!("{}/settings/companion", bridge_base_url()))
        .bearer_auth(token)
        .json(&value)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?
        .json::<CompanionWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn get_companion() -> Result<CompanionWire, String> {
    get_companion_impl().await
}

#[tauri::command]
async fn set_companion(value: CompanionWire) -> Result<CompanionWire, String> {
    set_companion_impl(value).await
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SchedulingWire {
    pub mode: String,
    pub work_start: String,
    pub work_end: String,
    pub max_daily_hours: f64,
    pub protected_blocks: String,
    pub allow_moving_meetings: bool,
}

pub async fn get_scheduling_impl() -> Result<SchedulingWire, String> {
    api_request::<SchedulingWire>(reqwest::Method::GET, "/settings/scheduling", None).await
}

pub async fn set_scheduling_impl(value: SchedulingWire) -> Result<SchedulingWire, String> {
    let token = session_token()?;
    reqwest::Client::new()
        .put(format!("{}/settings/scheduling", bridge_base_url()))
        .bearer_auth(token)
        .json(&value)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?
        .json::<SchedulingWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn get_scheduling() -> Result<SchedulingWire, String> {
    get_scheduling_impl().await
}

#[tauri::command]
async fn set_scheduling(value: SchedulingWire) -> Result<SchedulingWire, String> {
    set_scheduling_impl(value).await
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ModelRoutingWire {
    pub conversation: String,
    pub planning: String,
    pub coding: String,
    pub vision: String,
    pub allow_paid: bool,
    pub reasoning_effort: String,
    pub reasoning_workloads: Vec<String>,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AvailableModelWire {
    pub id: String,
    pub name: String,
    pub free: bool,
}

pub async fn get_personality_impl() -> Result<PersonalityWire, String> {
    api_request::<PersonalityWire>(reqwest::Method::GET, "/settings/personality", None).await
}

pub async fn set_personality_impl(value: PersonalityWire) -> Result<PersonalityWire, String> {
    let token = session_token()?;
    reqwest::Client::new()
        .put(format!("{}/settings/personality", bridge_base_url()))
        .bearer_auth(token)
        .json(&value)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?
        .json::<PersonalityWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

pub async fn get_model_routing_impl() -> Result<ModelRoutingWire, String> {
    api_request::<ModelRoutingWire>(reqwest::Method::GET, "/settings/models", None).await
}

pub async fn set_model_routing_impl(value: ModelRoutingWire) -> Result<ModelRoutingWire, String> {
    let token = session_token()?;
    reqwest::Client::new()
        .put(format!("{}/settings/models", bridge_base_url()))
        .bearer_auth(token)
        .json(&value)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?
        .json::<ModelRoutingWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

pub async fn available_models_impl() -> Result<Vec<AvailableModelWire>, String> {
    api_request::<Vec<AvailableModelWire>>(
        reqwest::Method::GET,
        "/settings/models/available",
        None,
    )
    .await
}

#[tauri::command]
async fn get_personality() -> Result<PersonalityWire, String> {
    get_personality_impl().await
}

#[tauri::command]
async fn set_personality(value: PersonalityWire) -> Result<PersonalityWire, String> {
    set_personality_impl(value).await
}

#[tauri::command]
async fn get_model_routing() -> Result<ModelRoutingWire, String> {
    get_model_routing_impl().await
}

#[tauri::command]
async fn set_model_routing(value: ModelRoutingWire) -> Result<ModelRoutingWire, String> {
    set_model_routing_impl(value).await
}

#[tauri::command]
async fn list_available_models() -> Result<Vec<AvailableModelWire>, String> {
    available_models_impl().await
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ConversationContextWire {
    pub approx_tokens: i64,
    pub message_count: i64,
    pub has_summary: bool,
    pub summary: String,
}

pub async fn get_conversation_context_impl(
    conversation_id: String,
) -> Result<ConversationContextWire, String> {
    api_request::<ConversationContextWire>(
        reqwest::Method::GET,
        &format!("/conversations/{conversation_id}/context"),
        None,
    )
    .await
}

#[tauri::command]
async fn get_conversation_context(
    conversation_id: String,
) -> Result<ConversationContextWire, String> {
    get_conversation_context_impl(conversation_id).await
}

pub async fn google_connector_status_impl() -> Result<GoogleConnectorWire, String> {
    api_request::<GoogleConnectorWire>(
        reqwest::Method::GET,
        "/connectors/google/status",
        None,
    )
    .await
}

pub async fn google_set_client_id_impl(client_id: String) -> Result<GoogleConnectorWire, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .post(format!(
            "{}/connectors/google/client-id",
            bridge_base_url()
        ))
        .bearer_auth(token)
        .json(&serde_json::json!({ "clientId": client_id }))
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<GoogleConnectorWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

pub async fn google_set_client_secret_impl(secret: String) -> Result<GoogleConnectorWire, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .post(format!(
            "{}/connectors/google/client-secret",
            bridge_base_url()
        ))
        .bearer_auth(token)
        .json(&serde_json::json!({ "clientSecret": secret }))
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<GoogleConnectorWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

pub async fn google_connect_impl() -> Result<GoogleConnectWire, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .post(format!("{}/connectors/google/connect", bridge_base_url()))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<GoogleConnectWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

pub async fn google_finish_impl(state: String) -> Result<GoogleConnectorWire, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .post(format!("{}/connectors/google/finish", bridge_base_url()))
        .bearer_auth(token)
        .json(&serde_json::json!({ "state": state }))
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<GoogleConnectorWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

pub async fn google_disconnect_impl() -> Result<GoogleConnectorWire, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .post(format!("{}/connectors/google/disconnect", bridge_base_url()))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<GoogleConnectorWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

#[tauri::command]
async fn google_connector_status() -> Result<GoogleConnectorWire, String> {
    google_connector_status_impl().await
}

#[tauri::command]
async fn google_set_client_id(client_id: String) -> Result<GoogleConnectorWire, String> {
    google_set_client_id_impl(client_id).await
}

#[tauri::command]
async fn google_set_client_secret(secret: String) -> Result<GoogleConnectorWire, String> {
    google_set_client_secret_impl(secret).await
}

#[tauri::command]
async fn google_connect() -> Result<GoogleConnectWire, String> {
    google_connect_impl().await
}

#[tauri::command]
async fn google_finish(state: String) -> Result<GoogleConnectorWire, String> {
    google_finish_impl(state).await
}

#[tauri::command]
async fn google_disconnect() -> Result<GoogleConnectorWire, String> {
    google_disconnect_impl().await
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MemoryWire {
    pub id: String,
    pub category: String,
    pub content: String,
    pub source: String,
    pub created_at: String,
    pub updated_at: String,
    pub expires_at: Option<String>,
}

pub async fn list_memories_impl() -> Result<Vec<MemoryWire>, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .get(format!("{}/memories", bridge_base_url()))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<Vec<MemoryWire>>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

pub async fn update_memory_impl(
    memory_id: String,
    content: String,
) -> Result<MemoryWire, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .patch(format!("{}/memories/{}", bridge_base_url(), memory_id))
        .bearer_auth(token)
        .json(&serde_json::json!({"content": content}))
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<MemoryWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

pub async fn delete_memory_impl(memory_id: String) -> Result<(), String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .delete(format!("{}/memories/{}", bridge_base_url(), memory_id))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    Ok(())
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MemoryProposalWire {
    pub id: String,
    pub kind: String,
    pub keep_id: String,
    pub duplicate_ids: Vec<String>,
    pub reason: String,
    pub created_at: String,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ManageSleepWire {
    pub weights_settled: i64,
    pub consolidation_proposals: i64,
    pub expiry_proposals: i64,
}

pub async fn supersede_memory_impl(
    memory_id: String,
    content: String,
) -> Result<MemoryWire, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .post(format!("{}/memories/{}/supersede", bridge_base_url(), memory_id))
        .bearer_auth(token)
        .json(&serde_json::json!({"content": content}))
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<MemoryWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

pub async fn list_memory_proposals_impl() -> Result<Vec<MemoryProposalWire>, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .get(format!("{}/memories/proposals", bridge_base_url()))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<Vec<MemoryProposalWire>>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

pub async fn manage_sleep_impl() -> Result<ManageSleepWire, String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .post(format!("{}/memories/manage/sleep", bridge_base_url()))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    response
        .json::<ManageSleepWire>()
        .await
        .map_err(|error| format!("invalid agent response: {error}"))
}

async fn decide_memory_proposal_impl(proposal_id: String, approve: bool) -> Result<(), String> {
    let token = session_token()?;
    let action = if approve { "approve" } else { "reject" };
    let response = reqwest::Client::new()
        .post(format!(
            "{}/memories/proposals/{}/{}",
            bridge_base_url(),
            proposal_id,
            action
        ))
        .bearer_auth(token)
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    Ok(())
}

#[tauri::command]
async fn list_memories() -> Result<Vec<MemoryWire>, String> {
    list_memories_impl().await
}

#[tauri::command]
async fn update_memory(memory_id: String, content: String) -> Result<MemoryWire, String> {
    update_memory_impl(memory_id, content).await
}

#[tauri::command]
async fn delete_memory(memory_id: String) -> Result<(), String> {
    delete_memory_impl(memory_id).await
}

#[tauri::command]
async fn supersede_memory(memory_id: String, content: String) -> Result<MemoryWire, String> {
    supersede_memory_impl(memory_id, content).await
}

#[tauri::command]
async fn list_memory_proposals() -> Result<Vec<MemoryProposalWire>, String> {
    list_memory_proposals_impl().await
}

#[tauri::command]
async fn manage_sleep() -> Result<ManageSleepWire, String> {
    manage_sleep_impl().await
}

#[tauri::command]
async fn approve_memory_proposal(proposal_id: String) -> Result<(), String> {
    decide_memory_proposal_impl(proposal_id, true).await
}

#[tauri::command]
async fn reject_memory_proposal(proposal_id: String) -> Result<(), String> {
    decide_memory_proposal_impl(proposal_id, false).await
}

#[tauri::command]
async fn list_tasks() -> Result<Vec<TaskWire>, String> {
    list_tasks_impl().await
}

#[tauri::command]
async fn get_task(task_id: String) -> Result<TaskDetailWire, String> {
    get_task_impl(task_id).await
}

#[tauri::command]
async fn cancel_task(task_id: String) -> Result<(), String> {
    cancel_task_impl(task_id).await
}

#[tauri::command]
async fn decide_approval(
    approval_id: String,
    approved: bool,
    remember: bool,
    scope: Option<String>,
) -> Result<(), String> {
    let token = session_token()?;
    let response = reqwest::Client::new()
        .post(format!(
            "{}/approvals/{}/decide",
            bridge_base_url(),
            approval_id
        ))
        .bearer_auth(token)
        .json(&serde_json::json!({
            "approved": approved,
            "remember": remember,
            "scope": scope.unwrap_or_else(|| "once".to_string()),
        }))
        .send()
        .await
        .map_err(|error| format!("agent bridge unavailable: {error}"))?;
    if !response.status().is_success() {
        return Err(format!("agent bridge returned {}", response.status()));
    }
    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let result = tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_clipboard_manager::init())
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, shortcut, _event| {
                    let keys = shortcut.to_string();
                    if keys.contains("Shift") && keys.contains("O") {
                        // Cycle the companion design without opening Settings.
                        let _ = app.emit_to("companion", "companion-cycle-preset", ());
                        return;
                    }
                    if keys.contains("Shift") && keys.contains("P") {
                        if let Some(window) = app.get_webview_window("companion") {
                            let visible = window.is_visible().unwrap_or(false);
                            if visible {
                                let _ = window.hide();
                            } else {
                                let _ = window.show();
                                let _ = window.set_focus();
                            }
                        }
                        return;
                    }
                    if keys.contains("Shift") {
                        // Push-to-talk: the chat view toggles recording.
                        let _ = app.emit("voice-toggle", ());
                        return;
                    }
                    if let Some(window) = app.get_webview_window("overlay") {
                        if window.is_visible().unwrap_or(false) {
                            let _ = window.hide();
                        } else {
                            let _ = window.show();
                            let _ = window.set_focus();
                            let _ = window.center();
                        }
                    }
                })
                .build(),
        )
        .setup(|app| {
            // In production the bundled agent must be started by the app itself.
            // Development uses scripts/dev.ps1 instead.
            if !tauri::is_dev() {
                let message = match spawn_bundled_agent(app) {
                    Ok(message) => message,
                    Err(error) => format!("ERROR: {error}"),
                };
                let log = std::env::temp_dir().join("personal-agent-setup.log");
                let _ = std::fs::write(log, message);
                // A bundle failure must not prevent the window from opening.
            }
            // Alt+Space summons the frameless context overlay over any app.
            if let Err(error) = app.global_shortcut().register("Alt+Space") {
                let _ = std::fs::write(
                    std::env::temp_dir().join("personal-agent-shortcut.log"),
                    format!("Alt+Space registration failed: {error}"),
                );
            }
            let _ = app.global_shortcut().register("Ctrl+Shift+M");
            let _ = app.global_shortcut().register("Alt+Shift+P");
            let _ = app.global_shortcut().register("Alt+Shift+O");
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            get_status,
            set_companion_visible,
            set_companion_preset,
            notify,
            send_message,
            list_conversations,
            get_conversation_messages,
            decide_approval,
            list_tasks,
            get_task,
            cancel_task,
            list_memories,
            update_memory,
            delete_memory,
            supersede_memory,
            list_memory_proposals,
            manage_sleep,
            approve_memory_proposal,
            reject_memory_proposal,
            get_monitoring,
            set_monitoring,
            get_settings,
            set_kilo_key,
            get_conversation_context,
            get_personality,
            set_personality,
            get_companion,
            set_companion,
            get_autonomy_rules,
            set_autonomy_rules,
            get_scheduling,
            set_scheduling,
            get_roots,
            set_roots,
            get_desktop_context,
            resume_task,
            get_local_model,
            set_local_model,
            get_agent_control,
            set_agent_control,
            prompt_improver_questions,
            prompt_improver_improve,
            list_jobs,
            list_job_templates,
            create_job,
            approve_job,
            pause_job,
            resume_job,
            cancel_job,
            get_voice_status,
            transcribe_audio,
            synthesize_speech,
            list_model_catalog,
            pull_model,
            start_model_pull,
            get_model_pull_status,
            remove_model,
            get_model_routing,
            set_model_routing,
            list_available_models,
            google_connector_status,
            google_set_client_id,
            google_set_client_secret,
            google_connect,
            google_finish,
            google_disconnect,
            list_mcp_servers,
            add_mcp_server,
            remove_mcp_server,
            test_mcp_server,
            reconnect_mcp_server,
            check_mcp_server,
            start_mcp_oauth,
            finish_mcp_oauth,
            cancel_mcp_oauth,
            disconnect_mcp_server,
            list_mcp_tools,
            set_mcp_tool,
            list_calendar_events,
            get_calendar_mode,
            set_calendar_mode,
            get_pair_code,
            list_mobile_devices,
            list_automations,
            create_automation,
            update_automation,
            delete_automation,
            run_automation,
            list_automation_runs,
            list_notifications,
            delete_notification
        ])
        .run(tauri::generate_context!());

    if let Ok(mut guard) = AGENT_CHILD.lock() {
        if let Some(child) = guard.as_mut() {
            let _ = child.kill();
        }
    }
    result.expect("error while running tauri application");
}
