//! End-to-end check of the native bridge command against a running local agent.
//!
//! Run with `scripts/verify-bridge.ps1`, which starts the Python bridge with a
//! session token and sets `PERSONAL_AGENT_SESSION_TOKEN` / `AGENT_BASE_URL`.

use personal_agent_desktop_lib::{
    delete_memory_impl, get_messages_impl, get_monitoring_impl, get_task_impl,
    list_conversations_impl, list_memories_impl, list_tasks_impl, send_message_impl,
    set_monitoring_impl, update_memory_impl,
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

#[test]
fn memory_round_trip_through_the_native_shell() {
    tauri::async_runtime::block_on(send_message_impl(
        "I prefer dark mode".to_string(),
        None,
        |_event| {},
    ))
    .expect("bridge call should succeed");

    let memories = tauri::async_runtime::block_on(list_memories_impl())
        .expect("memory list should succeed");
    let saved = memories.iter().find(|item| item.content == "dark mode");
    assert!(saved.is_some());

    let id = saved.unwrap().id.clone();
    let updated = tauri::async_runtime::block_on(update_memory_impl(
        id.clone(),
        "light mode".to_string(),
    ))
    .expect("memory update should succeed");
    assert_eq!(updated.content, "light mode");

    tauri::async_runtime::block_on(delete_memory_impl(id)).expect("delete should succeed");
    let remaining = tauri::async_runtime::block_on(list_memories_impl())
        .expect("memory list should succeed");
    assert!(remaining.iter().all(|item| item.content != "light mode"));
}

#[test]
fn monitoring_toggles_round_trip() {
    let initial = tauri::async_runtime::block_on(get_monitoring_impl())
        .expect("monitoring read should succeed");
    assert!(initial.cpu);
    assert!(!initial.battery);

    let updated = tauri::async_runtime::block_on(set_monitoring_impl(
        "battery".to_string(),
        true,
    ))
    .expect("monitoring write should succeed");
    assert!(updated.battery);
}
