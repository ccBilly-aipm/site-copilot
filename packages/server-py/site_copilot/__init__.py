"""site-copilot server package (Layer 2 + Layer 3)."""
from .fastapi_adapter import mount_site_copilot
from .models import (
    AgentEvent,
    GuideSpec,
    ModelSettings,
    PageContext,
    Principal,
    RouteDecision,
    SkillDescriptor,
    ToolSpec,
    validate_page_context,
)
from .router import Router, build_system_prompt, format_untrusted_page_context
from .security import (
    BridgePausedError,
    BridgeTimeoutError,
    BridgeUnavailableError,
    ConcurrencyGuard,
    ConfirmationError,
    ConfirmationTokenManager,
    CopilotError,
    PermissionDeniedError,
    RateLimitError,
    ToolExecutionError,
    ValidationError,
    build_redacted_trace,
    redact_error,
)
from .skills import load_skills_dir, parse_skill_markdown
from .stores import ConversationStore, JsonlConversationStore, MemoryConversationStore
from .tool_bridge import ToolBridge, ToolCallContext, ToolCallResult

__all__ = [
    "AgentEvent",
    "BridgePausedError",
    "BridgeTimeoutError",
    "BridgeUnavailableError",
    "ConcurrencyGuard",
    "ConfirmationError",
    "ConfirmationTokenManager",
    "ConversationStore",
    "CopilotError",
    "GuideSpec",
    "JsonlConversationStore",
    "MemoryConversationStore",
    "ModelSettings",
    "PageContext",
    "PermissionDeniedError",
    "Principal",
    "RateLimitError",
    "RouteDecision",
    "Router",
    "SkillDescriptor",
    "ToolBridge",
    "ToolCallContext",
    "ToolCallResult",
    "ToolExecutionError",
    "ToolSpec",
    "ValidationError",
    "build_redacted_trace",
    "build_system_prompt",
    "format_untrusted_page_context",
    "load_skills_dir",
    "mount_site_copilot",
    "parse_skill_markdown",
    "redact_error",
    "validate_page_context",
]
