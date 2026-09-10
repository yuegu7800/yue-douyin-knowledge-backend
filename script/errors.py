from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class PipelineStageError(RuntimeError):
    """A stable, API-safe description of a failed pipeline stage."""

    stage: str
    code: str
    message: str
    retryable: bool = False
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        RuntimeError.__init__(self, self.message)

    def to_payload(self, request_id: str) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "success": False,
            # Keep the original field for Obsidian plugin compatibility.
            "error": self.message,
            "error_code": self.code,
            "stage": self.stage,
            "retryable": self.retryable,
            "request_id": request_id,
        }
        if self.details:
            payload["details"] = self.details
        return payload
