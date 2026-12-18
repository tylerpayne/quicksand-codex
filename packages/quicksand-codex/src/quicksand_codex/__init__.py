"""Run a prompt in a disposable Codex-style Linux environment."""

from ._sandbox import DEFAULT_MODEL, CodexSandbox
from ._types import AgentResult

__all__ = ["DEFAULT_MODEL", "AgentResult", "CodexSandbox"]
