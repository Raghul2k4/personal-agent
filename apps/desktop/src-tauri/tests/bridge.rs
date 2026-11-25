//! End-to-end check of the native bridge command against a running local agent.
//!
//! Run with `scripts/verify-bridge.ps1`, which starts the Python bridge with a
//! session token and sets `PERSONAL_AGENT_SESSION_TOKEN` / `AGENT_BASE_URL`.

use personal_agent_desktop_lib::{
    get_messages_impl, get_task_impl, list_conversations_impl, list_tasks_impl,
    send_message_impl,
};

#[test]
fn stream_round_trip_through_local_bridge() {
    let mut events = Vec::new();
    let response = tauri::async_runtime::block_on(send_message_impl(
        "hello".to_string(),
        None,
        |event| events.push(event),
    ))
    .expect("bridge call should succeed");

    assert_eq!(response.reply, "echo: hello");
    assert!(!response.conversation_id.is_empty());
    assert!(!response.conversation_id.eq("default"));
    assert!(events.iter().any(|event| event.contains("\"delta\"")));
    assert!(events.iter().any(|event| event.contains("\"done\"")));
}

#[test]
fn history_is_persisted_and_listed() {
    let response = tauri::async_runtime::block_on(send_message_impl(
        "remember me".to_string(),
        None,
        |_event| {},
    ))
    .expect("bridge call should succeed");

    let runtime = tauri::async_runtime::block_on(async {
        let conversations = list_conversations_impl().await.expect("list should succeed");
        let messages = get_messages_impl(response.conversation_id.clone())
            .await
            .expect("history should succeed");
        (conversations, messages)
    });

    assert!(runtime.0.iter().any(|item| item.id == response.conversation_id));
    assert_eq!(runtime.1.len(), 2);
    assert_eq!(runtime.1[0].content, "remember me");
    assert_eq!(runtime.1[1].content, "echo: remember me");
}

#[test]
fn task_state_is_exposed_to_the_native_shell() {
    tauri::async_runtime::block_on(send_message_impl(
        "track me".to_string(),
        None,
        |_event| {},
    ))
    .expect("bridge call should succeed");

    let detail = tauri::async_runtime::block_on(async {
        let tasks = list_tasks_impl().await.expect("task list should succeed");
        assert!(!tasks.is_empty());
        get_task_impl(tasks[0].id.clone())
            .await
            .expect("task detail should succeed")
    });

    assert_eq!(detail.status, "succeeded");
    assert_eq!(detail.steps.len(), 3);
}
