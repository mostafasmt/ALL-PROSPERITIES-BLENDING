"""Exception hierarchy and structured diagnostic issues.

Calculations never fail silently. Recoverable problems are reported as
:class:`Issue` objects attached to results; unrecoverable problems raise a
subclass of :class:`APBError` with a machine-readable ``code``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Severity(str, Enum):
    """Severity of a diagnostic issue (ordered from least to most severe)."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return _SEVERITY_RANK[self]


_SEVERITY_RANK = {Severity.INFO: 0, Severity.WARNING: 1, Severity.ERROR: 2, Severity.CRITICAL: 3}


@dataclass(frozen=True)
class Issue:
    """A structured diagnostic message.

    ``code`` is a stable identifier (e.g. ``"BLEND.MISSING_DATA"``) that user
    interfaces and tests can rely on; ``message`` is human readable.
    """

    code: str
    severity: Severity
    message: str
    context: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity.value,
            "message": self.message,
            "context": dict(self.context),
        }


def info(code: str, message: str, **context: Any) -> Issue:
    return Issue(code, Severity.INFO, message, context)


def warning(code: str, message: str, **context: Any) -> Issue:
    return Issue(code, Severity.WARNING, message, context)


def error(code: str, message: str, **context: Any) -> Issue:
    return Issue(code, Severity.ERROR, message, context)


def critical(code: str, message: str, **context: Any) -> Issue:
    return Issue(code, Severity.CRITICAL, message, context)


def max_severity(issues: list[Issue] | tuple[Issue, ...]) -> Severity | None:
    if not issues:
        return None
    return max((i.severity for i in issues), key=lambda s: s.rank)


class APBError(Exception):
    """Base class for all engine errors."""

    code = "APB.ERROR"

    def __init__(self, message: str, *, code: str | None = None, **context: Any) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        self.context = context

    def to_issue(self) -> Issue:
        return Issue(self.code, Severity.ERROR, str(self), dict(self.context))


class UnitError(APBError):
    """Unknown unit, malformed unit expression, or dimensional mismatch."""

    code = "UNIT.ERROR"


class ValidationError(APBError):
    """Input data violates a physical or logical constraint."""

    code = "VALIDATION.ERROR"


class InsufficientDataError(APBError):
    """A calculation cannot be performed reliably with the supplied data."""

    code = "DATA.INSUFFICIENT"


class ConvergenceError(APBError):
    """A numerical method failed to converge."""

    code = "NUMERIC.CONVERGENCE"


class NotFoundError(APBError):
    """A referenced entity (material, property, component, rule) does not exist."""

    code = "NOT_FOUND"
