"""Per-extraction progress. CLI and synchronous callers need no callback."""
from __future__ import annotations

import math
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable, Iterator

_Reporter = Callable[[str, dict], None]
_reporter: ContextVar[_Reporter | None] = ContextVar("extraction_progress", default=None)


@contextmanager
def reporting_to(callback: _Reporter) -> Iterator[None]:
    token = _reporter.set(callback)
    try:
        yield
    finally:
        _reporter.reset(token)


def report(stage: str, current: float = 0, total: float = 0, unit: str = "") -> None:
    callback = _reporter.get()
    if callback is None:
        return
    progress = {}
    if unit and math.isfinite(current) and current >= 0:
        progress = {"current": round(current, 2), "unit": unit}
        if math.isfinite(total) and total > 0:
            progress["total"] = round(total, 2)
    callback(stage, progress)
