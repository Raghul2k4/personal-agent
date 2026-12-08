"""Request/response shapes mirrored from `packages/contracts`."""

from __future__ import annotations

from pydantic import AliasGenerator, BaseModel, ConfigDict, Field


def to_camel(name: str) -> str:
    """Convert snake_case field names to the camelCase used by the TS contract."""
    head, *tail = name.split("_")
    return head + "".join(part.capitalize() for part in tail)


class ContractModel(BaseModel):
    """Base model that accepts and emits camelCase names."""

    model_config = ConfigDict(
        alias_generator=AliasGenerator(
            validation_alias=to_camel,
            serialization_alias=to_camel,
        ),
        populate_by_name=True,
    )


class ChatRequest(ContractModel):
    """Input to a chat turn."""

    message: str = Field(min_length=1)
    conversation_id: str | None = None
    seamless: bool = False
    fast: bool = False
    plan_steps: list[str] = Field(default_factory=list)
    resume_task_id: str | None = None


class ChatResponse(ContractModel):
    """Output of a chat turn."""

    reply: str
    conversation_id: str


class ConversationSummary(ContractModel):
    """A conversation as shown in the history list."""

    id: str
    title: str
    created_at: str
    updated_at: str


class MessageRecord(ContractModel):
    """Persisted raw chat message, never a memory."""

    id: int
    conversation_id: str
    role: str
    content: str
    created_at: str


class ApprovalDecisionRequest(ContractModel):
    """User response to a pending approval request."""

    approved: bool
    remember: bool = False
    scope: str = "once"  # once | task | always


class MobilePairRequest(ContractModel):
    code: str
    name: str = "Mobile"


class MobileTaskRequest(ContractModel):
    device_token: str
    message: str = Field(min_length=1)


class MobileApprovalRequest(ContractModel):
    device_token: str
    approved: bool
    remember: bool = False


class AutomationRecord(ContractModel):
    id: str
    name: str
    trigger_kind: str
    trigger_value: str
    action_kind: str
    action_value: str
    enabled: bool
    status: str
    next_run_at: str | None = None
    last_run_at: str | None = None
    max_retries: int
    created_at: str


class AutomationCreateRequest(ContractModel):
    name: str
    trigger_kind: str
    trigger_value: str
    action_kind: str
    action_value: str
    max_retries: int = 2


class AutomationUpdateRequest(ContractModel):
    enabled: bool | None = None
    status: str | None = None


class AutomationRunRecord(ContractModel):
    id: str
    automation_id: str
    status: str
    attempt: int
    result: str | None = None
    error: str | None = None
    started_at: str
    finished_at: str | None = None


class NotificationRecord(ContractModel):
    id: str
    kind: str
    title: str
    body: str
    dedupe_key: str
    created_at: str


class CalendarEventRecord(ContractModel):
    id: str
    title: str
    start_at: str
    end_at: str
    source: str
    created_at: str


class CalendarModeRequest(ContractModel):
    mode: str


class MCPServerRecord(ContractModel):
    id: str
    name: str
    command: str
    args: list[str]
    cwd: str | None = None
    status: str
    last_error: str | None = None
    created_at: str
    transport: str = "stdio"
    url: str | None = None
    has_token: bool = False
    last_connected_at: str | None = None
    tool_count: int = 0
    auth_mode: str = "bearer"


class MCPToolRecordSchema(ContractModel):
    id: str
    server_id: str
    name: str
    external_name: str
    description: str
    enabled: bool
    permission: str = "execute"


class MCPServerCreateRequest(ContractModel):
    name: str
    command: str = ""
    args: list[str] = []
    cwd: str | None = None
    transport: str = "stdio"
    url: str | None = None
    token: str | None = None
    auth_mode: str = "bearer"


class MCPOAuthStart(ContractModel):
    authorization_url: str
    state: str
    redirect_uri: str


class MCPOAuthFinish(ContractModel):
    expires_in: int | None = None
    scope: str | None = None
    has_refresh_token: bool = False


class MCPToolUpdateRequest(ContractModel):
    enabled: bool | None = None
    permission: str | None = None


class MonitoringSettingsRecord(ContractModel):
    """Which system metrics the agent is allowed to collect."""

    cpu: bool
    memory: bool
    disk: bool
    battery: bool
    network: bool


class SettingsRecord(ContractModel):
    """Non-secret runtime configuration shown in the UI."""

    model: str
    provider: str
    base_url: str
    has_api_key: bool


class KiloKeyRequest(ContractModel):
    """The only place a secret crosses the bridge; it is written to the OS store."""

    key: str = Field(min_length=1)


class ModelCatalogItemRecord(ContractModel):
    name: str
    label: str
    kind: str
    size_b: float
    mobile_ok: bool
    description: str
    ollama: bool
    installed: bool


class ModelActionRequest(ContractModel):
    name: str = Field(min_length=1)


class ModelActionResponse(ContractModel):
    ok: bool
    message: str


class VoiceStatusRecord(ContractModel):
    stt_available: bool
    tts_engine: str


class TranscribeRequest(ContractModel):
    audio: str = Field(min_length=1)
    extension: str = ".webm"


class TranscribeResponse(ContractModel):
    text: str


class SpeakRequest(ContractModel):
    text: str = Field(min_length=1)


class AutonomyRuleRecord(ContractModel):
    id: str
    tool: str
    action_class: str
    effect: str
    note: str = ""


class AutonomyRuleListRequest(ContractModel):
    rules: list[AutonomyRuleRecord]


class AgentControlRecord(ContractModel):
    paused: bool
    reason: str = ""
    updatedAt: str = ""


class AgentControlRequest(ContractModel):
    paused: bool
    reason: str = ""


class AuditVerifyRecord(ContractModel):
    ok: bool
    checked: int
    brokenId: int | None = None
    legacy: int = 0
    message: str


class LocalModelRecord(ContractModel):
    enabled: bool
    # Empty = omitted by the client; the agent then derives cloud/local from
    # `enabled`. Responses always carry a concrete mode.
    mode: str = ""
    workloads: dict[str, str] = Field(default_factory=dict)
    base_url: str
    conversation: str
    planning: str
    coding: str
    vision: str
    stt: str
    tts: str


class DesktopContextRecord(ContractModel):
    window_title: str
    clipboard_text: str
    selected_text: str


class RootsSettingsRecord(ContractModel):
    allowed_roots: list[str]
    excluded_paths: list[str]


class SchedulingRecord(ContractModel):
    mode: str
    work_start: str
    work_end: str
    max_daily_hours: float
    protected_blocks: str
    allow_moving_meetings: bool


class CompanionSettingsRecord(ContractModel):
    checkins_enabled: bool
    checkin_minutes: int
    checkin_prompt: str
    proactive_notifications: bool
    presence_enabled: bool = False
    sass: str = "playful"
    presence_preset: str = "blob"


class PersonalityRecord(ContractModel):
    name: str
    tone: str
    verbosity: str
    boundaries: str
    instructions: str


class PersonaBundleRecord(ContractModel):
    id: str
    name: str
    personality: dict[str, str] = Field(default_factory=dict)
    enabled_tools: list[str] = Field(default_factory=list)
    note: str = ""


class PersonaListRequest(ContractModel):
    items: list[PersonaBundleRecord]


class ActivePersonaRequest(ContractModel):
    persona_id: str | None = None


class ClarifyingQuestionRecord(ContractModel):
    id: str
    question: str
    why: str = ""
    suggestedAnswers: list[str] = Field(default_factory=list)
    allowFreeform: bool = True
    skippable: bool = True


class ClarifyResultRecord(ContractModel):
    questions: list[ClarifyingQuestionRecord]
    notes: str = ""
    honestFallback: bool = False


class PromptImproverRequest(ContractModel):
    prompt: str


class AnsweredQuestion(ContractModel):
    questionId: str = ""
    question: str = ""
    answer: str = ""


class PromptImproveRequest(ContractModel):
    prompt: str
    answers: list[AnsweredQuestion] = Field(default_factory=list)


class ImprovedPromptRecord(ContractModel):
    original: str
    improvedPrompt: str
    assumptions: list[str] = Field(default_factory=list)
    openQuestions: list[str] = Field(default_factory=list)
    changes: list[str] = Field(default_factory=list)
    preserved: list[str] = Field(default_factory=list)
    answered: list[AnsweredQuestion] = Field(default_factory=list)
    honestFallback: bool = False


class ModelRoutingRecord(ContractModel):
    conversation: str
    planning: str
    coding: str
    vision: str
    allow_paid: bool
    reasoning_effort: str = "medium"
    reasoning_workloads: list[str] = Field(
        default_factory=lambda: ["conversation"]
    )


class AvailableModelRecord(ContractModel):
    id: str
    name: str
    free: bool


class ConversationContext(ContractModel):
    """Non-secret view of what the model currently sees for a conversation."""

    approx_tokens: int
    message_count: int
    has_summary: bool
    summary: str


class GoogleClientIdRequest(ContractModel):
    """A public OAuth client id — safe to store in local settings."""

    client_id: str = Field(min_length=1)


class GoogleClientSecretRequest(ContractModel):
    """OAuth client secret — written only to the OS credential store."""

    client_secret: str = Field(min_length=1)


class GoogleConnectRequest(ContractModel):
    state: str = Field(min_length=1)


class GoogleConnectResponse(ContractModel):
    state: str
    auth_url: str


class GoogleConnectorStatus(ContractModel):
    """Non-secret state of the Google connector."""

    connected: bool
    client_id_configured: bool
    client_secret_configured: bool
    email: str
    scopes: list[str]
    expires_at: float | None


class MemoryRecord(ContractModel):
    """Structured memory metadata. Embeddings never leave the runtime."""

    id: str
    category: str
    content: str
    source: str
    created_at: str
    updated_at: str
    expires_at: str | None = None


class MemoryUpdateRequest(ContractModel):
    """Editable fields of a memory."""

    content: str | None = None
    category: str | None = None


class SupersedeMemoryRequest(ContractModel):
    """Replace a memory with a reviewed successor, keeping the old one archived."""

    content: str
    category: str | None = None


class MemoryProposalRecord(ContractModel):
    """A Manage-layer change waiting for human approval."""

    id: str
    kind: str
    keep_id: str
    duplicate_ids: list[str]
    reason: str
    created_at: str


class ManageSleepReport(ContractModel):
    """What an unattended Manage pass did. It never invalidates truth."""

    weights_settled: int
    consolidation_proposals: int
    expiry_proposals: int


class TaskRecord(ContractModel):
    """Persisted task state."""

    id: str
    description: str
    status: str
    mode: str
    created_at: str
    updated_at: str
    result: str | None = None


class TaskStepRecord(ContractModel):
    """One execution step of a task."""

    id: int
    task_id: str
    title: str
    status: str
    detail: str | None = None
    created_at: str
    updated_at: str


class TaskDetail(TaskRecord):
    """A task together with its ordered steps."""

    steps: list[TaskStepRecord]


class JobCreateRequest(ContractModel):
    """Create a durable job from a goal (planning happens immediately)."""

    goal: str = Field(min_length=1)
    workspace: str = ""
    max_steps: int = 12
    deadline_minutes: int = 60
    template: str = ""


class JobStepRecord(ContractModel):
    title: str
    status: str
    detail: str = ""


class JobRecord(ContractModel):
    """One durable job and its persisted step states."""

    id: str
    goal: str
    workspace: str
    status: str
    template: str = ""
    steps: list[JobStepRecord] = Field(default_factory=list)
    max_steps: int = 12
    deadline_minutes: int = 60
    detail: str = ""
    report_path: str | None = None
    created_at: str = ""
    updated_at: str = ""
    started_at: str | None = None
    finished_at: str | None = None


class JobTemplateRecord(ContractModel):
    name: str
    label: str
    goal: str
