from __future__ import annotations

import json
import logging
import re
import sys
from contextvars import ContextVar, Token
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_REQUEST_ID: ContextVar[str] = ContextVar("request_id", default="-")
_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")
_EXTRA_FIELDS = (
    "event",
    "stage",
    "error_code",
    "method",
    "path",
    "status",
    "duration_ms",
    "retryable",
    "extractor",
)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", _REQUEST_ID.get()),
        }
        for field in _EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            payload["traceback"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


class ConsoleFormatter(logging.Formatter):
    """Compact human-readable console output; the file keeps full JSON."""

    def format(self, record: logging.LogRecord) -> str:
        timestamp = datetime.now().astimezone().strftime("%H:%M:%S")
        message = _ANSI_ESCAPE.sub("", record.getMessage()).strip()
        request_id = getattr(record, "request_id", _REQUEST_ID.get())
        context: list[str] = []
        for field in ("event", "stage", "extractor", "error_code", "status"):
            value = getattr(record, field, None)
            if value is not None:
                context.append(f"{field}={value}")
        request_part = f" [{request_id}]" if request_id != "-" else ""
        context_part = f" ({', '.join(context)})" if context else ""
        output = f"{timestamp} {record.levelname}{request_part} {message}{context_part}"
        if record.exc_info:
            output += "\n" + self.formatException(record.exc_info)
        return output


def _force_utf8_console() -> None:
    # Avoid mojibake in Windows terminals using a legacy code page.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            try:
                reconfigure(encoding="utf-8", errors="backslashreplace")
            except (OSError, ValueError):
                pass


def configure_logging(log_dir: Path, *, level: int = logging.INFO) -> Path:
    _force_utf8_console()
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "backend.log"

    root = logging.getLogger()
    if getattr(root, "_capture_logging_configured", False):
        return log_path

    json_formatter = JsonFormatter()
    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(ConsoleFormatter())
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(json_formatter)

    root.handlers.clear()
    root.setLevel(level)
    root.addHandler(console)
    root.addHandler(file_handler)
    root._capture_logging_configured = True  # type: ignore[attr-defined]
    return log_path


def set_request_id(value: str) -> Token[str]:
    return _REQUEST_ID.set(value)


def reset_request_id(token: Token[str]) -> None:
    _REQUEST_ID.reset(token)
