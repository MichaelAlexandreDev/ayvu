"""Map recovery evidence to bounded resume refusal codes."""
from __future__ import annotations

from ..translation import RecoveryReason


# Corruption blocks recovery first; otherwise a live run precedes policy and source changes.
_REFUSAL_CODES = (
    (RecoveryReason.PROJECT_CORRUPT, "integrity_failed"),
    (RecoveryReason.ACTIVE_LEASE, "job_in_progress"),
    (RecoveryReason.POLICY_DENIED, "policy_denied"),
    (RecoveryReason.SOURCE_CHANGED, "source_changed"),
    (RecoveryReason.SOURCE_MISSING, "source_missing"),
    (RecoveryReason.SOURCE_UNREADABLE, "source_unreadable"),
    (RecoveryReason.INVOCATION_UNAVAILABLE, "invocation_unavailable"),
    (RecoveryReason.JOB_STATE_NOT_RESUMABLE, "job_not_resumable"),
)


def refusal_code(reasons: tuple[RecoveryReason, ...]) -> str:
    for reason, code in _REFUSAL_CODES:
        if reason in reasons:
            return code
    return "not_recoverable"
