//! End-to-end check of the native bridge command against a running local agent.
//!
//! Run with `scripts/verify-bridge.ps1`, which starts the Python bridge with a
//! session token and sets `PERSONAL_AGENT_SESSION_TOKEN` / `AGENT_BASE_URL`.

use personal_agent_desktop_lib::send_message_impl;

#[test]
fn stream_round_trip_through_local_bridge() {
    let mut events = Vec::new();
    let response = tauri::async_runtime::block_on(send_message_impl(
        "hello".to_string(),
        Some("conv-1".to_string()),
        |event| events.push(event),
    ))
    .expect("bridge call should succeed");

    assert_eq!(response.reply, "echo: hello");
    assert_eq!(response.conversation_id, "conv-1");
    assert!(events.iter().any(|event| event.contains("\"delta\"")));
    assert!(events.iter().any(|event| event.contains("\"done\"")));
}
