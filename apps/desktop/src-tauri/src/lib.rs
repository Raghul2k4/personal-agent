use serde::Serialize;

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ShellStatus {
    version: &'static str,
    mode: &'static str,
    bridge: &'static str,
}

/// Reports the native shell state to the UI.
///
/// Slice 0 proves the Tauri IPC path. Slice 1 replaces `bridge` with the
/// real local agent connection state.
#[tauri::command]
fn get_status() -> ShellStatus {
    ShellStatus {
        version: env!("CARGO_PKG_VERSION"),
        mode: "companion",
        bridge: "not_connected",
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![get_status])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
