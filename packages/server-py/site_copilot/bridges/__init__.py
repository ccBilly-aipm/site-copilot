"""Pluggable AgentBridge implementations (Layer 3)."""
from .base import AgentBridge, BridgeTurnRequest
from .mock_bridge import MockAgentBridge
from .openai_compat import OpenAICompatibleBridge
from .pi_rpc import PiRpcBridge

__all__ = [
    "AgentBridge",
    "BridgeTurnRequest",
    "MockAgentBridge",
    "OpenAICompatibleBridge",
    "PiRpcBridge",
]
