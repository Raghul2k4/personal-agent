"""FastAPI application for the local bridge."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import time
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

import personal_agent.runtime as runtime
from personal_agent.automation.engine import (
    default_approval_handler as automation_default_approval_handler,
)
from personal_agent.automation.engine import engine
from personal_agent.automation.store import (
    add_automation,
    delete_automation,
    delete_notification,
    get_automation,
    list_automations,
    list_notifications,
    list_runs,
    set_automation,
)
from personal_agent.calendar.providers import CalendarError, calendar_provider
from personal_agent.credentials import get_kilo_key, store_kilo_key
from personal_agent.desktop_context import snapshot as desktop_snapshot
from personal_agent.google_auth import (
    ConnectorError,
    begin_connect,
    finish_connect,
)
from personal_agent.google_auth import (
    disconnect as google_disconnect,
)
from personal_agent.google_auth import (
    set_client_id as set_google_client_id,
)
from personal_agent.google_auth import (
    set_client_secret as set_google_client_secret,
)
from personal_agent.google_auth import (
    status as google_status,
)
from personal_agent.health import probe
from personal_agent.local_models import catalog as model_catalog
from personal_agent.local_models import (
    delete_model,
    installed_models,
    pull_model,
    pull_status,
    start_pull,
)
from personal_agent.mcp.manager import manager as mcp_manager
from personal_agent.memory.manage import (
    approve_proposal,
    get_proposal,
    list_proposals,
    reject_proposal,
)
from personal_agent.memory.manage import sleep as manage_sleep
from personal_agent.memory.migrate import migrate_database_memories
from personal_agent.memory.store import (
    delete_memory,
    list_memories,
    supersede_memory,
    update_memory,
)
from personal_agent.mobile.store import (
    add_task,
    finish_task,
    get_device_by_token,
    list_devices,
    list_pending_approvals,
    pair_device,
)
from personal_agent.mobile.store import (
    list_tasks as list_mobile_tasks,
)
from personal_agent.preferences import (
    AutonomyRule,
    ModelRouting,
    PersonaBundle,
    Personality,
    get_active_persona,
    get_active_persona_id,
    get_allowed_roots,
    get_autonomy_rules,
    get_companion,
    get_excluded_paths,
    get_local_model,
    get_models,
    get_personality,
    get_personas,
    get_scheduling,
    save_allowed_roots,
    save_autonomy_rules,
    save_companion,
    save_excluded_paths,
    save_local_model,
    save_models,
    save_personality,
    save_personas,
    save_scheduling,
    set_active_persona,
)
from personal_agent.providers.factory import PROVIDER_ENV
from personal_agent.providers.openai_compatible import (
    BASE_URL_ENV,
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    MODEL_ENV,
    auth_headers,
)
from personal_agent.runtime import broker, cancellations, monitoring
from personal_agent.security.audit import (
    list_audit,
    record_decision,
    resolve_approval,
    verify_chain,
)
from personal_agent.security.control import get_control, set_control
from personal_agent.security.monitoring import METRICS
from personal_agent.storage.conversations import (
    append_message,
    create_conversation,
    get_conversation,
    get_messages,
    list_conversations,
)
from personal_agent.storage.database import initialize, open_database
from personal_agent.storage.summaries import get_summary
from personal_agent.storage.tasks import (
    get_steps,
    get_task,
    list_tasks,
    set_task_status,
)
from personal_agent.voice import local as local_voice

from .config import token_matches
from .schemas import (
    ActivePersonaRequest,
    AgentControlRecord,
    AgentControlRequest,
    AnsweredQuestion,
    ApprovalDecisionRequest,
    AuditVerifyRecord,
    AutomationCreateRequest,
    AutomationRecord,
    AutomationRunRecord,
    AutomationUpdateRequest,
    AutonomyRuleListRequest,
    AutonomyRuleRecord,
    AvailableModelRecord,
    CalendarEventRecord,
    CalendarModeRequest,
    ChatRequest,
    ChatResponse,
    ClarifyingQuestionRecord,
    ClarifyResultRecord,
    CompanionSettingsRecord,
    ConversationContext,
    ConversationSummary,
    DesktopContextRecord,
    GoogleClientIdRequest,
    GoogleClientSecretRequest,
    GoogleConnectorStatus,
    GoogleConnectRequest,
    GoogleConnectResponse,
    ImprovedPromptRecord,
    JobCreateRequest,
    JobRecord,
    JobStepRecord,
    JobTemplateRecord,
    KiloKeyRequest,
    LocalModelRecord,
    ManageSleepReport,
    MCPOAuthFinish,
    MCPOAuthStart,
    MCPServerCreateRequest,
    MCPServerRecord,
    MCPToolRecordSchema,
    MCPToolUpdateRequest,
    MemoryProposalRecord,
    MemoryRecord,
    MemoryUpdateRequest,
    MessageRecord,
    MobileApprovalRequest,
    MobilePairRequest,
    MobileTaskRequest,
    ModelActionRequest,
    ModelActionResponse,
    ModelCatalogItemRecord,
    ModelRoutingRecord,
    MonitoringSettingsRecord,
    NotificationRecord,
    PersonaBundleRecord,
    PersonaListRequest,
    PersonalityRecord,
    PromptImproveRequest,
    PromptImproverRequest,
    RootsSettingsRecord,
    SchedulingRecord,
    SettingsRecord,
    SpeakRequest,
    SupersedeMemoryRequest,
    TaskDetail,
    TaskRecord,
    TaskStepRecord,
    TranscribeRequest,
    TranscribeResponse,
    VoiceStatusRecord,
)
from .streaming import chat_events

_bearer = HTTPBearer(auto_error=False)
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]


def verify_token(credentials: Credentials = None) -> None:
    """Reject requests without a valid session token."""
    if credentials is None or not token_matches(credentials.credentials):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid session token",
            headers={"WWW-Authenticate": "Bearer"},
        )


_AUTOMATION_TITLE = re.compile(
    r"^(?:use|call|run|please\s+use)\s+"
    r"(?:ui_automation|plan_schedule|terminal|desktop_input|browser_\w+|file_\w+|google_\w+|memory_\w+)\b",
    re.IGNORECASE,
)
_ACTION_PREFIX = re.compile(r"^(?:use|call|run|launch|open|read|please\s+)\s+", re.IGNORECASE)
_WINDOWS_PATH = re.compile(r"^[A-Za-z]:\\(?:.*\\)?([^\\\s]+)")


def _friendly_title(text: str) -> str:
    """Turn a first message into a short title a human wants to scan."""
    normalized = " ".join(text.split())
    if not normalized:
        return "New conversation"
    if _AUTOMATION_TITLE.match(normalized):
        return "Automation task"
    normalized = _ACTION_PREFIX.sub("", normalized)
    path = _WINDOWS_PATH.match(normalized)
    if path:
        normalized = path.group(1)
    normalized = normalized.strip(" \"'`")
    if not normalized:
        return "Automation task"
    if len(normalized) > 44:
        head = normalized[:44]
        boundary = head.rfind(" ")
        normalized = f"{(head[:boundary] if boundary > 20 else head).rstrip()}…"
    return normalized[0].upper() + normalized[1:]


def _resolve_conversation(
    connection: sqlite3.Connection, requested: str | None, first_message: str = ""
) -> str:
    """Reuse an existing conversation or create one titled from its first message."""
    if requested and get_conversation(connection, requested) is not None:
        return requested
    return create_conversation(connection, title=_friendly_title(first_message)).id


def create_app() -> FastAPI:
    """Build the bridge application, including local storage migrations."""
    initialize()
    mcp_manager.register_tools()
    migrate_database_memories()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        engine.approval_handler = automation_default_approval_handler
        await engine.start()
        from personal_agent.jobs import recover_interrupted

        recover_interrupted()
        from personal_agent.companion import checkin_loop

        checkin_task = asyncio.create_task(checkin_loop())
        try:
            yield
        finally:
            checkin_task.cancel()
            try:
                await checkin_task
            except asyncio.CancelledError:
                pass
            await engine.stop()

    app = FastAPI(
        title="Personal Agent Bridge", version="0.1.0", lifespan=lifespan
    )
    # Dev-only browser preview runs on Vite's port; the native app does not need CORS.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:1420", "http://127.0.0.1:1420"],
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {
            **probe(),
            "model": os.environ.get(MODEL_ENV, DEFAULT_MODEL),
            "provider": os.environ.get(PROVIDER_ENV, "openai"),
        }

    def _settings() -> SettingsRecord:
        return SettingsRecord(
            model=os.environ.get(MODEL_ENV, DEFAULT_MODEL),
            provider=os.environ.get(PROVIDER_ENV, "openai"),
            base_url=os.environ.get(BASE_URL_ENV, DEFAULT_BASE_URL),
            has_api_key=bool(get_kilo_key()),
        )

    @app.get("/settings", dependencies=[Depends(verify_token)])
    def get_settings() -> SettingsRecord:
        """Report non-secret configuration. The key itself is never returned."""
        return _settings()

    @app.post("/settings/kilo-key", dependencies=[Depends(verify_token)])
    def set_kilo_key(payload: KiloKeyRequest) -> SettingsRecord:
        """Store the gateway key in the OS credential store.

        The value is never logged, echoed, or written to the database.
        """
        try:
            store_kilo_key(payload.key)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _settings()

    @app.get("/settings/personality", dependencies=[Depends(verify_token)])
    def get_personality_settings() -> PersonalityRecord:
        return PersonalityRecord(**vars(get_personality()))

    @app.put("/settings/personality", dependencies=[Depends(verify_token)])
    def put_personality_settings(payload: PersonalityRecord) -> PersonalityRecord:
        save_personality(Personality(**payload.model_dump()))
        return PersonalityRecord(**vars(get_personality()))

    @app.get("/settings/persona/active", dependencies=[Depends(verify_token)])
    def get_active_persona_settings() -> PersonaBundleRecord | None:
        bundle = get_active_persona()
        return PersonaBundleRecord(**vars(bundle)) if bundle is not None else None

    @app.post("/settings/persona/active", dependencies=[Depends(verify_token)])
    def set_active_persona_settings(
        payload: ActivePersonaRequest,
    ) -> PersonaBundleRecord | None:
        try:
            bundle = set_active_persona(payload.persona_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return PersonaBundleRecord(**vars(bundle)) if bundle is not None else None

    @app.get("/settings/personas", dependencies=[Depends(verify_token)])
    def get_personas_settings() -> list[PersonaBundleRecord]:
        return [PersonaBundleRecord(**vars(b)) for b in get_personas()]

    @app.put("/settings/personas", dependencies=[Depends(verify_token)])
    def put_personas_settings(payload: PersonaListRequest) -> list[PersonaBundleRecord]:
        bundles = [
            PersonaBundle(
                id=item.id,
                name=item.name,
                personality=dict(item.personality),
                enabled_tools=list(item.enabled_tools),
                note=item.note,
            )
            for item in payload.items
        ]
        save_personas(bundles)
        # Clearing the active persona if it no longer exists keeps state honest.
        active = get_active_persona_id()
        if active is not None and all(b.id != active for b in bundles):
            set_active_persona(None)
        return [PersonaBundleRecord(**vars(b)) for b in get_personas()]

    @app.get("/settings/roots", dependencies=[Depends(verify_token)])
    def get_roots_settings() -> RootsSettingsRecord:
        return RootsSettingsRecord(
            allowed_roots=get_allowed_roots(), excluded_paths=get_excluded_paths()
        )

    @app.put("/settings/roots", dependencies=[Depends(verify_token)])
    def put_roots_settings(payload: RootsSettingsRecord) -> RootsSettingsRecord:
        save_allowed_roots(payload.allowed_roots)
        save_excluded_paths(payload.excluded_paths)
        return RootsSettingsRecord(
            allowed_roots=get_allowed_roots(), excluded_paths=get_excluded_paths()
        )

    @app.get("/settings/scheduling", dependencies=[Depends(verify_token)])
    def get_scheduling_settings() -> SchedulingRecord:
        return SchedulingRecord(**vars(get_scheduling()))

    @app.put("/settings/scheduling", dependencies=[Depends(verify_token)])
    def put_scheduling_settings(payload: SchedulingRecord) -> SchedulingRecord:
        from personal_agent.preferences import SchedulingSettings

        save_scheduling(SchedulingSettings(**payload.model_dump()))
        return SchedulingRecord(**vars(get_scheduling()))

    @app.get("/settings/companion", dependencies=[Depends(verify_token)])
    def get_companion_settings() -> CompanionSettingsRecord:
        return CompanionSettingsRecord(**vars(get_companion()))

    @app.put("/settings/companion", dependencies=[Depends(verify_token)])
    def put_companion_settings(
        payload: CompanionSettingsRecord,
    ) -> CompanionSettingsRecord:
        from personal_agent.preferences import CompanionSettings

        save_companion(CompanionSettings(**payload.model_dump()))
        return CompanionSettingsRecord(**vars(get_companion()))

    @app.get("/settings/autonomy-rules", dependencies=[Depends(verify_token)])
    def get_rules_endpoint() -> list[AutonomyRuleRecord]:
        return [AutonomyRuleRecord(**vars(rule)) for rule in get_autonomy_rules()]

    @app.put("/settings/autonomy-rules", dependencies=[Depends(verify_token)])
    def put_rules_endpoint(payload: AutonomyRuleListRequest) -> list[AutonomyRuleRecord]:
        saved = save_autonomy_rules(
            [AutonomyRule(**item.model_dump()) for item in payload.rules]
        )
        return [AutonomyRuleRecord(**vars(rule)) for rule in saved]

    @app.get("/settings/local-model", dependencies=[Depends(verify_token)])
    def get_local_model_settings() -> LocalModelRecord:
        return LocalModelRecord(**vars(get_local_model()))

    @app.put("/settings/local-model", dependencies=[Depends(verify_token)])
    def put_local_model_settings(payload: LocalModelRecord) -> LocalModelRecord:
        from personal_agent.preferences import LocalModelSettings

        save_local_model(LocalModelSettings(**payload.model_dump()))
        return LocalModelRecord(**vars(get_local_model()))

    @app.get("/settings/local-model/available", dependencies=[Depends(verify_token)])
    def available_local_models() -> list[str]:
        """Tags Ollama can actually serve, for the model pickers in Settings."""
        return installed_models()

    @app.get("/voice/status", dependencies=[Depends(verify_token)])
    def voice_status() -> VoiceStatusRecord:
        return VoiceStatusRecord(
            stt_available=local_voice.stt_status(), tts_engine=local_voice.tts_engine()
        )

    @app.post("/voice/transcribe", dependencies=[Depends(verify_token)])
    def voice_transcribe(payload: TranscribeRequest) -> TranscribeResponse:
        import base64

        try:
            audio = base64.b64decode(payload.audio, validate=True)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="invalid audio data") from exc
        try:
            text = local_voice.transcribe(audio, payload.extension)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return TranscribeResponse(text=text)

    @app.post("/voice/synthesize", dependencies=[Depends(verify_token)])
    def voice_synthesize(payload: SpeakRequest) -> Response:
        try:
            audio = local_voice.synthesize(payload.text)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return Response(content=audio, media_type="audio/wav")

    @app.get("/models/catalog", dependencies=[Depends(verify_token)])
    def model_library() -> list[ModelCatalogItemRecord]:
        installed = set(installed_models())
        records: list[ModelCatalogItemRecord] = []
        for item in model_catalog():
            data = dict(item)
            data["installed"] = str(item["name"]) in installed
            records.append(ModelCatalogItemRecord(**data))
        return records

    @app.post("/models/pull", dependencies=[Depends(verify_token)])
    def pull_model_endpoint(payload: ModelActionRequest) -> ModelActionResponse:
        result = pull_model(payload.name, install_runtime=True)
        return ModelActionResponse(**result)

    @app.post("/models/pull/start", dependencies=[Depends(verify_token)])
    def start_pull_endpoint(payload: ModelActionRequest) -> dict[str, object]:
        """Kick off a download in the background so the UI can show progress."""
        return start_pull(payload.name, install_runtime=True)

    @app.get("/models/pull/status/{job_id}", dependencies=[Depends(verify_token)])
    def pull_status_endpoint(job_id: str) -> dict[str, object]:
        return pull_status(job_id)

    @app.delete("/models/{name:path}", dependencies=[Depends(verify_token)])
    def delete_model_endpoint(name: str) -> ModelActionResponse:
        result = delete_model(name)
        return ModelActionResponse(**result)

    @app.get("/settings/models", dependencies=[Depends(verify_token)])
    def get_model_settings() -> ModelRoutingRecord:
        return ModelRoutingRecord(**vars(get_models()))

    @app.put("/settings/models", dependencies=[Depends(verify_token)])
    def put_model_settings(payload: ModelRoutingRecord) -> ModelRoutingRecord:
        save_models(ModelRouting(**payload.model_dump()))
        return ModelRoutingRecord(**vars(get_models()))

    @app.get("/settings/models/available", dependencies=[Depends(verify_token)])
    def available_models() -> list[AvailableModelRecord]:
        """Model list from the gateway, marked free/paid via pricing metadata."""
        key = get_kilo_key()
        if not key:
            raise HTTPException(status_code=400, detail="Gateway key not configured")
        base = os.environ.get(BASE_URL_ENV, DEFAULT_BASE_URL)
        try:
            response = httpx.get(
                f"{base}/models", headers=auth_headers(key), timeout=20
            )
            response.raise_for_status()
            items = response.json().get("data", [])
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        records: list[AvailableModelRecord] = []
        for item in items:
            pricing = item.get("pricing") or {}
            try:
                free = float(pricing.get("prompt", 1)) == 0 and float(
                    pricing.get("completion", 1)
                ) == 0
            except (TypeError, ValueError):
                free = False
            records.append(
                AvailableModelRecord(
                    id=str(item.get("id", "")),
                    name=str(item.get("name", item.get("id", ""))),
                    free=free,
                )
            )
        # The gateway exposes hundreds of models. Keep every free model in the
        # picker (Beam is far down the list) and only then fill with paid ones.
        free_models = [record for record in records if record.free]
        paid_models = [record for record in records if not record.free]
        return (free_models + paid_models)[:200]

    @app.get("/connectors/google/status", dependencies=[Depends(verify_token)])
    def connector_google_status() -> GoogleConnectorStatus:
        return GoogleConnectorStatus(**google_status())

    @app.post("/connectors/google/client-id", dependencies=[Depends(verify_token)])
    def connector_google_client_id(
        payload: GoogleClientIdRequest,
    ) -> GoogleConnectorStatus:
        try:
            set_google_client_id(payload.client_id)
        except ConnectorError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return GoogleConnectorStatus(**google_status())

    @app.post("/connectors/google/client-secret", dependencies=[Depends(verify_token)])
    def connector_google_client_secret(
        payload: GoogleClientSecretRequest,
    ) -> GoogleConnectorStatus:
        try:
            set_google_client_secret(payload.client_secret)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return GoogleConnectorStatus(**google_status())

    @app.post("/connectors/google/connect", dependencies=[Depends(verify_token)])
    def connector_google_connect() -> GoogleConnectResponse:
        try:
            state, auth_url = begin_connect()
        except ConnectorError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return GoogleConnectResponse(state=state, auth_url=auth_url)

    @app.post("/connectors/google/finish", dependencies=[Depends(verify_token)])
    def connector_google_finish(payload: GoogleConnectRequest) -> GoogleConnectorStatus:
        try:
            finish_connect(payload.state)
        except ConnectorError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return GoogleConnectorStatus(**google_status())

    @app.post("/connectors/google/disconnect", dependencies=[Depends(verify_token)])
    def connector_google_disconnect() -> GoogleConnectorStatus:
        google_disconnect()
        return GoogleConnectorStatus(**google_status())

    @app.get("/conversations", dependencies=[Depends(verify_token)])
    def conversations() -> list[ConversationSummary]:
        with open_database() as connection:
            return [
                ConversationSummary(**vars(item))
                for item in list_conversations(connection)
            ]

    @app.get("/conversations/{conversation_id}/messages", dependencies=[Depends(verify_token)])
    def messages(conversation_id: str) -> list[MessageRecord]:
        with open_database() as connection:
            return [
                MessageRecord(**vars(item))
                for item in get_messages(connection, conversation_id)
            ]

    def _mobile_device(token: str):
        device = get_device_by_token(token)
        if device is None:
            raise HTTPException(status_code=401, detail="device is not paired")
        return device

    @app.get(
        "/conversations/{conversation_id}/context", dependencies=[Depends(verify_token)]
    )
    def conversation_context(conversation_id: str) -> ConversationContext:
        with open_database() as connection:
            summary = get_summary(connection, conversation_id)
            messages = [
                item
                for item in get_messages(connection, conversation_id)
                if item.id > (summary.up_to_message_id if summary else 0)
            ][-24:]
        characters = sum(len(item.content) for item in messages)
        if summary:
            characters += len(summary.summary)
        return ConversationContext(
            approx_tokens=characters // 4,
            message_count=len(messages),
            has_summary=bool(summary),
            summary=summary.summary if summary else "",
        )

    @app.get("/desktop/context", dependencies=[Depends(verify_token)])
    def desktop_context() -> DesktopContextRecord:
        return DesktopContextRecord(**vars(desktop_snapshot()))

    @app.get("/mobile/pair-code", dependencies=[Depends(verify_token)])
    def mobile_pair_code() -> dict[str, object]:
        return {
            "code": runtime.pairing_code,
            "expiresAt": runtime.pairing_expires_at,
        }

    @app.post("/mobile/pair")
    def mobile_pair(request: MobilePairRequest) -> dict[str, str]:
        if time.time() > runtime.pairing_expires_at:
            raise HTTPException(status_code=400, detail="pairing code expired")
        try:
            device = pair_device(request.code, runtime.pairing_code, request.name)
        except ValueError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        runtime.rotate_pairing_code()
        return {"deviceToken": device.token, "deviceId": device.id}

    @app.get("/mobile/devices", dependencies=[Depends(verify_token)])
    def mobile_devices() -> list[dict[str, str]]:
        return [
            {"id": item.id, "name": item.name, "pairedAt": item.paired_at}
            for item in list_devices()
        ]

    @app.get("/mobile/state")
    def mobile_state(device_token: str) -> dict[str, object]:
        device = _mobile_device(device_token)
        with open_database() as connection:
            tasks = [
                {
                    "id": item.id,
                    "message": item.message,
                    "status": item.status,
                    "result": item.result,
                }
                for item in list_mobile_tasks(connection, device.id)
            ]
            approvals = list_pending_approvals(connection)
        return {
            "tasks": tasks,
            "approvals": approvals,
            "notifications": [
                {"title": item.title, "body": item.body}
                for item in list_notifications()[:10]
            ],
        }

    @app.post("/mobile/tasks")
    async def mobile_task(request: MobileTaskRequest) -> dict[str, str]:
        device = _mobile_device(request.device_token)
        task = add_task(device.id, request.message)
        with open_database() as connection:
            conversation = create_conversation(connection, request.message[:60])
        reply = ""
        try:
            async for frame in chat_events(
                ChatRequest(
                    message=request.message, conversation_id=conversation.id
                ),
                conversation.id,
            ):
                event = json.loads(frame.removeprefix("data:"))
                if event["type"] == "delta":
                    reply += event["text"]
        except Exception as exc:
            finish_task(task.id, str(exc), "failed")
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        finish_task(task.id, reply or "No reply generated")
        return {"taskId": task.id, "reply": reply}

    @app.post("/mobile/approvals/{approval_id}")
    def mobile_approval(
        approval_id: str, request: MobileApprovalRequest
    ) -> dict[str, bool]:
        _mobile_device(request.device_token)
        accepted = broker.decide(
            approval_id, request.approved, request.remember
        )
        if not accepted:
            resolve_approval(
                approval_id, "approved" if request.approved else "denied"
            )
        return {"ok": True}

    @app.get("/automation/approvals", dependencies=[Depends(verify_token)])
    def automation_approvals() -> list[dict[str, object]]:
        from personal_agent.automation.engine import pending_approval_events

        return list(pending_approval_events[-30:])

    @app.get("/automations", dependencies=[Depends(verify_token)])
    def automations() -> list[AutomationRecord]:
        return [AutomationRecord(**vars(item)) for item in list_automations()]

    @app.post("/automations", dependencies=[Depends(verify_token)])
    def create_automation(request: AutomationCreateRequest) -> AutomationRecord:
        try:
            item = add_automation(
                request.name,
                request.trigger_kind,
                request.trigger_value,
                request.action_kind,
                request.action_value,
                request.max_retries,
            )
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return AutomationRecord(**vars(item))

    @app.patch("/automations/{automation_id}", dependencies=[Depends(verify_token)])
    def update_automation(
        automation_id: str, change: AutomationUpdateRequest
    ) -> AutomationRecord:
        if get_automation(automation_id) is None:
            raise HTTPException(status_code=404, detail="unknown automation")
        set_automation(
            automation_id, enabled=change.enabled, status=change.status
        )
        updated = get_automation(automation_id)
        assert updated is not None
        return AutomationRecord(**vars(updated))

    @app.delete("/automations/{automation_id}", dependencies=[Depends(verify_token)])
    def remove_automation(automation_id: str) -> dict[str, bool]:
        return {"ok": delete_automation(automation_id)}

    @app.post("/automations/{automation_id}/run", dependencies=[Depends(verify_token)])
    async def run_automation(automation_id: str) -> dict[str, str]:
        item = get_automation(automation_id)
        if item is None:
            raise HTTPException(status_code=404, detail="unknown automation")
        result = await engine.run_now(item)
        return {"result": result}

    @app.get("/automation-runs", dependencies=[Depends(verify_token)])
    def automation_runs(automation_id: str | None = None) -> list[AutomationRunRecord]:
        return [
            AutomationRunRecord(**vars(item))
            for item in list_runs(automation_id)
        ]

    @app.get("/notifications", dependencies=[Depends(verify_token)])
    def notifications() -> list[NotificationRecord]:
        return [NotificationRecord(**vars(item)) for item in list_notifications()]

    @app.delete("/notifications/{notification_id}", dependencies=[Depends(verify_token)])
    def remove_notification(notification_id: str) -> dict[str, bool]:
        return {"ok": delete_notification(notification_id)}

    @app.get("/calendar/events", dependencies=[Depends(verify_token)])
    def calendar_events() -> list[CalendarEventRecord]:
        try:
            events = calendar_provider().list_events()
        except CalendarError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return [
            CalendarEventRecord(
                id=event.id,
                title=event.title,
                start_at=event.start_at,
                end_at=event.end_at,
                source=event.source,
                created_at=event.created_at,
            )
            for event in events
        ]

    @app.get("/calendar/mode", dependencies=[Depends(verify_token)])
    def calendar_mode() -> dict[str, str]:
        return {"mode": runtime.calendar_mode}

    @app.patch("/calendar/mode", dependencies=[Depends(verify_token)])
    def set_calendar_mode(change: CalendarModeRequest) -> dict[str, str]:
        if change.mode not in {"read-only", "suggest"}:
            raise HTTPException(
                status_code=400,
                detail="mode must be 'read-only' or 'suggest'",
            )
        runtime.calendar_mode = change.mode
        return {"mode": runtime.calendar_mode}

    def _mcp_record(item: object) -> MCPServerRecord:
        return MCPServerRecord(
            id=item.id,  # type: ignore[attr-defined]
            name=item.name,  # type: ignore[attr-defined]
            command=item.command,  # type: ignore[attr-defined]
            args=item.args,  # type: ignore[attr-defined]
            cwd=item.cwd,  # type: ignore[attr-defined]
            status=item.status,  # type: ignore[attr-defined]
            last_error=item.last_error,  # type: ignore[attr-defined]
            created_at=item.created_at,  # type: ignore[attr-defined]
            transport=item.transport,  # type: ignore[attr-defined]
            url=item.url,  # type: ignore[attr-defined]
            has_token=bool(item.auth_key_id),  # type: ignore[attr-defined]
            last_connected_at=item.last_connected_at,  # type: ignore[attr-defined]
            tool_count=item.tool_count,  # type: ignore[attr-defined]
            auth_mode=item.auth_mode,  # type: ignore[attr-defined]
        )

    @app.get("/mcp/servers", dependencies=[Depends(verify_token)])
    def mcp_servers() -> list[MCPServerRecord]:
        return [_mcp_record(item) for item in mcp_manager.list_servers()]

    @app.post("/mcp/servers", dependencies=[Depends(verify_token)])
    def add_mcp_server(request: MCPServerCreateRequest) -> MCPServerRecord:
        try:
            item = mcp_manager.add_server(
                request.name,
                request.command,
                request.args,
                request.cwd,
                transport=request.transport,
                url=request.url,
                token=request.token,
                auth_mode=request.auth_mode,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _mcp_record(item)

    @app.delete("/mcp/servers/{server_id}", dependencies=[Depends(verify_token)])
    def remove_mcp_server(server_id: str) -> dict[str, bool]:
        removed = mcp_manager.remove_server(server_id)
        mcp_manager.register_tools()
        return {"ok": removed}

    @app.post("/mcp/servers/{server_id}/test", dependencies=[Depends(verify_token)])
    async def test_mcp_server(server_id: str) -> MCPServerRecord:
        try:
            item = await mcp_manager.test_server(server_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return _mcp_record(item)

    @app.post("/mcp/servers/{server_id}/reconnect", dependencies=[Depends(verify_token)])
    async def reconnect_mcp_server(server_id: str) -> MCPServerRecord:
        try:
            item = await mcp_manager.reconnect(server_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return _mcp_record(item)

    @app.post("/mcp/servers/{server_id}/disconnect", dependencies=[Depends(verify_token)])
    def disconnect_mcp_server(server_id: str) -> dict[str, bool]:
        return {"ok": mcp_manager.disconnect(server_id)}

    @app.post("/mcp/servers/{server_id}/check", dependencies=[Depends(verify_token)])
    async def check_mcp_server(server_id: str) -> MCPServerRecord:
        try:
            item = await mcp_manager.check_server(server_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return _mcp_record(item)

    @app.get("/mcp/health", dependencies=[Depends(verify_token)])
    def mcp_health() -> list[MCPServerRecord]:
        """Last known state of every server, for monitoring views."""
        return [_mcp_record(item) for item in mcp_manager.list_servers()]

    @app.post("/mcp/servers/{server_id}/oauth/start", dependencies=[Depends(verify_token)])
    def start_mcp_oauth(server_id: str) -> MCPOAuthStart:
        try:
            result = mcp_manager.start_oauth(server_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return MCPOAuthStart(
            authorization_url=str(result["authorizationUrl"]),
            state=str(result["state"]),
            redirect_uri=str(result["redirectUri"]),
        )

    @app.post("/mcp/servers/{server_id}/oauth/finish", dependencies=[Depends(verify_token)])
    async def finish_mcp_oauth(
        server_id: str, timeout: int = 180
    ) -> MCPOAuthFinish:
        try:
            result = await asyncio.to_thread(
                mcp_manager.finish_oauth, server_id, min(max(timeout, 10), 300)
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return MCPOAuthFinish(
            expires_in=result.get("expiresIn"),  # type: ignore[arg-type]
            scope=result.get("scope"),  # type: ignore[arg-type]
            has_refresh_token=bool(result.get("hasRefreshToken")),
        )

    @app.post("/mcp/servers/{server_id}/oauth/cancel", dependencies=[Depends(verify_token)])
    def cancel_mcp_oauth(server_id: str) -> dict[str, bool]:
        return {"ok": mcp_manager.cancel_oauth(server_id)}

    @app.get("/mcp/tools", dependencies=[Depends(verify_token)])
    def mcp_tools() -> list[MCPToolRecordSchema]:
        return [
            MCPToolRecordSchema(
                id=item.id,
                server_id=item.server_id,
                name=item.name,
                external_name=item.external_name,
                description=item.description,
                enabled=item.enabled,
                permission=item.permission,
            )
            for item in mcp_manager.list_tools()
        ]

    @app.patch("/mcp/tools/{tool_id}", dependencies=[Depends(verify_token)])
    def set_mcp_tool(tool_id: str, change: MCPToolUpdateRequest) -> dict[str, bool]:
        ok = True
        if change.enabled is not None:
            ok = mcp_manager.set_tool_enabled(tool_id, change.enabled)
        if change.permission is not None:
            try:
                ok = mcp_manager.set_tool_permission(tool_id, change.permission) and ok
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": ok}

    @app.get("/monitoring", dependencies=[Depends(verify_token)])
    def monitoring_settings() -> MonitoringSettingsRecord:
        return MonitoringSettingsRecord(
            cpu=monitoring.cpu,
            memory=monitoring.memory,
            disk=monitoring.disk,
            battery=monitoring.battery,
            network=monitoring.network,
        )

    @app.patch("/monitoring", dependencies=[Depends(verify_token)])
    def update_monitoring(changes: dict[str, bool]) -> MonitoringSettingsRecord:
        for key, value in changes.items():
            if key not in METRICS:
                raise HTTPException(status_code=400, detail=f"unknown metric: {key}")
            setattr(monitoring, key, value)
        return monitoring_settings()

    @app.get("/memories", dependencies=[Depends(verify_token)])
    def memories() -> list[MemoryRecord]:
        return [
            MemoryRecord(
                id=item.id,
                category=item.category,
                content=item.content,
                source=item.source,
                created_at=item.created_at,
                updated_at=item.updated_at,
                expires_at=item.expires_at,
            )
            for item in list_memories()
        ]

    @app.patch("/memories/{memory_id}", dependencies=[Depends(verify_token)])
    def edit_memory(memory_id: str, change: MemoryUpdateRequest) -> MemoryRecord:
        updated = update_memory(
            memory_id, content=change.content, category=change.category
        )
        if updated is None:
            raise HTTPException(status_code=404, detail="unknown memory")
        return MemoryRecord(
            id=updated.id,
            category=updated.category,
            content=updated.content,
            source=updated.source,
            created_at=updated.created_at,
            updated_at=updated.updated_at,
            expires_at=updated.expires_at,
        )

    @app.delete("/memories/{memory_id}", dependencies=[Depends(verify_token)])
    def remove_memory(memory_id: str) -> dict[str, bool]:
        return {"ok": delete_memory(memory_id)}

    @app.post("/memories/{memory_id}/supersede", dependencies=[Depends(verify_token)])
    def replace_memory(
        memory_id: str, change: SupersedeMemoryRequest
    ) -> MemoryRecord:
        successor = supersede_memory(
            memory_id, change.content, category=change.category
        )
        if successor is None:
            raise HTTPException(status_code=404, detail="unknown memory")
        return MemoryRecord(
            id=successor.id,
            category=successor.category,
            content=successor.content,
            source=successor.source,
            created_at=successor.created_at,
            updated_at=successor.updated_at,
            expires_at=successor.expires_at,
        )

    @app.get("/memories/proposals", dependencies=[Depends(verify_token)])
    def memory_proposals() -> list[MemoryProposalRecord]:
        return [
            MemoryProposalRecord(
                id=item.id,
                kind=item.kind,
                keep_id=item.keep_id,
                duplicate_ids=list(item.duplicate_ids),
                reason=item.reason,
                created_at=item.created_at,
            )
            for item in list_proposals()
        ]

    @app.post("/memories/manage/sleep", dependencies=[Depends(verify_token)])
    def run_manage_sleep() -> ManageSleepReport:
        report = manage_sleep()
        return ManageSleepReport(
            weights_settled=report.weights_settled,
            consolidation_proposals=report.consolidation_proposals,
            expiry_proposals=report.expiry_proposals,
        )

    @app.post(
        "/memories/proposals/{proposal_id}/approve",
        dependencies=[Depends(verify_token)],
    )
    def approve_memory_proposal(proposal_id: str) -> dict[str, bool]:
        proposal = get_proposal(proposal_id)
        targets = (
            list(proposal.duplicate_ids)
            if proposal is not None and proposal.kind == "consolidate"
            else ([proposal.keep_id] if proposal is not None else [])
        )
        ok = approve_proposal(proposal_id)
        if ok:
            with open_database() as connection:
                for identifier in targets:
                    connection.execute(
                        "DELETE FROM memories WHERE id = ?", (identifier,)
                    )
                connection.commit()
        return {"ok": ok}

    @app.post(
        "/memories/proposals/{proposal_id}/reject",
        dependencies=[Depends(verify_token)],
    )
    def reject_memory_proposal(proposal_id: str) -> dict[str, bool]:
        return {"ok": reject_proposal(proposal_id)}

    @app.get("/tasks", dependencies=[Depends(verify_token)])
    def tasks() -> list[TaskRecord]:
        with open_database() as connection:
            return [TaskRecord(**vars(item)) for item in list_tasks(connection)]

    @app.get("/tasks/{task_id}", dependencies=[Depends(verify_token)])
    def task(task_id: str) -> TaskDetail:
        with open_database() as connection:
            record = get_task(connection, task_id)
            if record is None:
                raise HTTPException(status_code=404, detail="unknown task")
            steps = [TaskStepRecord(**vars(item)) for item in get_steps(connection, task_id)]
        return TaskDetail(**vars(record), steps=steps)

    @app.post("/tasks/{task_id}/resume", dependencies=[Depends(verify_token)])
    async def resume_task(task_id: str) -> dict[str, bool]:
        """Resume a checkpointed seamless task from its last completed step."""
        from personal_agent.seamless import GraphCheckpoint

        state = GraphCheckpoint().load(task_id)
        if state is None:
            raise HTTPException(status_code=404, detail="no checkpoint for task")
        request = ChatRequest(
            message=str(state.get("message", "")),
            conversation_id=state.get("conversation_id"),
            seamless=True,
            resume_task_id=task_id,
        )
        async for _frame in chat_events(request, str(state.get("conversation_id", ""))):
            continue
        return {"ok": True}

    @app.post("/tasks/{task_id}/cancel", dependencies=[Depends(verify_token)])
    def cancel_task(task_id: str) -> dict[str, bool]:
        cancellations.cancel(task_id)
        with open_database() as connection:
            if get_task(connection, task_id) is not None:
                set_task_status(connection, task_id, "cancelled")
        return {"ok": True}

    @app.get("/audit", dependencies=[Depends(verify_token)])
    def audit() -> list[dict[str, object]]:
        """Recent tool permission decisions, for the Activity Center."""
        with open_database() as connection:
            return list_audit(connection)

    @app.get("/audit/verify", dependencies=[Depends(verify_token)])
    def audit_verify() -> AuditVerifyRecord:
        """Recompute the tamper-evident hash chain over the audit log."""
        status = verify_chain()
        return AuditVerifyRecord(
            ok=status.ok,
            checked=status.checked,
            brokenId=status.broken_id,
            legacy=status.legacy,
            message=status.message,
        )

    @app.get("/agent/control", dependencies=[Depends(verify_token)])
    def agent_control() -> AgentControlRecord:
        control = get_control()
        return AgentControlRecord(
            paused=control.paused, reason=control.reason, updatedAt=control.updated_at
        )

    @app.post("/prompt-improver/questions", dependencies=[Depends(verify_token)])
    async def prompt_improver_questions(
        payload: PromptImproverRequest,
    ) -> ClarifyResultRecord:
        """Ask up to 5 optional, suggested-answer clarifying questions."""
        from personal_agent.prompt_improver import clarifying_questions

        result = await clarifying_questions(payload.prompt)
        return ClarifyResultRecord(
            questions=[
                ClarifyingQuestionRecord(
                    id=q.id,
                    question=q.question,
                    why=q.why,
                    suggestedAnswers=q.suggested_answers,
                    allowFreeform=q.allow_freeform,
                    skippable=q.skippable,
                )
                for q in result.questions
            ],
            notes=result.notes,
            honestFallback=result.honest_fallback,
        )

    @app.post("/prompt-improver/improve", dependencies=[Depends(verify_token)])
    async def prompt_improver_improve(
        payload: PromptImproveRequest,
    ) -> ImprovedPromptRecord:
        """Rewrite a rough prompt into a detailed, faithful prompt."""
        from personal_agent.prompt_improver import improve_prompt

        result = await improve_prompt(
            payload.prompt,
            [
                {
                    "questionId": a.questionId,
                    "question": a.question,
                    "answer": a.answer,
                }
                for a in payload.answers
            ],
        )
        return ImprovedPromptRecord(
            original=result.original,
            improvedPrompt=result.improved_prompt,
            assumptions=result.assumptions,
            openQuestions=result.open_questions,
            changes=result.changes,
            preserved=result.preserved,
            answered=[
                AnsweredQuestion(
                    questionId=a.question_id, question=a.question, answer=a.answer
                )
                for a in result.answered
            ],
            honestFallback=result.honest_fallback,
        )

    def _job_record(job) -> JobRecord:
        return JobRecord(
            id=job.id,
            goal=job.goal,
            workspace=job.workspace,
            status=job.status,
            template=job.template,
            steps=[
                JobStepRecord(title=s.title, status=s.status, detail=s.detail)
                for s in job.steps
            ],
            max_steps=job.max_steps,
            deadline_minutes=job.deadline_minutes,
            detail=job.detail,
            report_path=job.report_path,
            created_at=job.created_at,
            updated_at=job.updated_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
        )

    @app.get("/jobs/templates", dependencies=[Depends(verify_token)])
    def job_templates() -> list[JobTemplateRecord]:
        from personal_agent.jobs import list_templates

        return [JobTemplateRecord(**item) for item in list_templates()]

    @app.post("/jobs", dependencies=[Depends(verify_token)])
    async def create_job(payload: JobCreateRequest) -> JobRecord:
        """Create a planned job (goal -> approved plan -> execution)."""
        from personal_agent.jobs import create_job as engine_create_job

        try:
            job = await engine_create_job(
                payload.goal,
                payload.workspace,
                max_steps=payload.max_steps,
                deadline_minutes=payload.deadline_minutes,
                template=payload.template,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _job_record(job)

    @app.get("/jobs", dependencies=[Depends(verify_token)])
    def list_jobs() -> list[JobRecord]:
        from personal_agent.jobs import list_jobs as engine_list_jobs

        return [_job_record(job) for job in engine_list_jobs()]

    @app.get("/jobs/{job_id}", dependencies=[Depends(verify_token)])
    def get_job(job_id: str) -> JobRecord:
        from personal_agent.jobs import get_job as engine_get_job

        job = engine_get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")
        return _job_record(job)

    @app.post("/jobs/{job_id}/approve", dependencies=[Depends(verify_token)])
    async def approve_job(job_id: str) -> JobRecord:
        """Approve the plan and start (or resume) execution in the background."""
        from personal_agent.jobs import start_job

        try:
            return _job_record(start_job(job_id))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/jobs/{job_id}/pause", dependencies=[Depends(verify_token)])
    def pause_job(job_id: str) -> JobRecord:
        from personal_agent.jobs import pause_job as engine_pause_job

        try:
            return _job_record(engine_pause_job(job_id))
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/jobs/{job_id}/resume", dependencies=[Depends(verify_token)])
    async def resume_job(job_id: str) -> JobRecord:
        from personal_agent.jobs import start_job

        try:
            return _job_record(start_job(job_id))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/jobs/{job_id}/cancel", dependencies=[Depends(verify_token)])
    def cancel_job(job_id: str) -> JobRecord:
        from personal_agent.jobs import cancel_job as engine_cancel_job

        try:
            return _job_record(engine_cancel_job(job_id))
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/companion/briefing", dependencies=[Depends(verify_token)])
    async def companion_briefing() -> NotificationRecord | None:
        """Build one honest daily briefing (no tools) and store it."""
        from personal_agent.companion import run_briefing_once

        notification = await run_briefing_once()
        if notification is None:
            return None
        return NotificationRecord(**vars(notification))

    @app.post("/agent/control", dependencies=[Depends(verify_token)])
    def set_agent_control(payload: AgentControlRequest) -> AgentControlRecord:
        """Global kill switch. Pausing also cancels work in flight."""
        control = set_control(payload.paused, payload.reason)
        cancelled = 0
        denied = 0
        if payload.paused:
            cancelled = len(cancellations.cancel_all())
            denied = broker.deny_all()
        record_decision(
            "agent",
            "admin",
            "paused" if control.paused else "resumed",
            detail=(
                f"reason={control.reason or '-'}; cancelled={cancelled}; "
                f"approvals_denied={denied}"
            ),
        )
        return AgentControlRecord(
            paused=control.paused, reason=control.reason, updatedAt=control.updated_at
        )

    @app.post("/approvals/{approval_id}/decide", dependencies=[Depends(verify_token)])
    async def decide_approval(
        approval_id: str, decision: ApprovalDecisionRequest
    ) -> dict[str, bool]:
        """Resolve a pending approval and unblock the waiting chat stream."""
        accepted = broker.decide(
            approval_id, decision.approved, decision.scope
        )
        if not accepted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="approval is not pending",
            )
        return {"ok": True}

    @app.post("/chat", dependencies=[Depends(verify_token)])
    async def chat(request: ChatRequest) -> ChatResponse:
        """Non-streaming turn using the same graph, tools and approvals as /chat/stream."""
        with open_database() as connection:
            conversation_id = _resolve_conversation(
                connection, request.conversation_id, request.message
            )
            append_message(connection, conversation_id, "user", request.message)
        reply = ""
        verified = False
        async for frame in chat_events(request, conversation_id):
            event = json.loads(frame.removeprefix("data:"))
            if event.get("type") == "delta":
                reply += str(event.get("text", ""))
            if event.get("type") == "task-finished":
                verified = event.get("status") == "succeeded"
        if not verified and not reply:
            raise HTTPException(status_code=502, detail="turn did not verify")
        return ChatResponse(reply=reply, conversation_id=conversation_id)

    @app.post("/chat/stream", dependencies=[Depends(verify_token)])
    async def chat_stream(request: ChatRequest) -> StreamingResponse:
        """Streaming turn: persist the user turn, then stream typed SSE frames."""
        with open_database() as connection:
            conversation_id = _resolve_conversation(
                connection, request.conversation_id, request.message
            )
            append_message(connection, conversation_id, "user", request.message)
        return StreamingResponse(
            chat_events(request, conversation_id), media_type="text/event-stream"
        )

    return app
