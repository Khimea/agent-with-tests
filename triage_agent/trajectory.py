"""What the agent did, recorded step by step so behaviour can be checked afterwards."""
from __future__ import annotations

from dataclasses import dataclass, field

ENDED = ("submitted", "max_steps", "refusal", "error", "no_tool_call")


@dataclass
class Call:
    step: int                 # 1-based index of the model turn that made the call
    id: str
    name: str
    args: dict
    output: dict | None       # what the tool returned 
    error: str | None         # validation message, exception text or the tool's own error
    valid: bool               # False when the tool name or arguments failed validation


@dataclass
class Trajectory:
    test_id: str
    calls: list[Call] = field(default_factory=list)
    verdict: dict | None = None
    ended: str = ""
    steps: int = 0            # model turns taken
    input_tokens: int = 0
    output_tokens: int = 0
    trace_id: str | None = None   # 32 hex chars when the run was traced
