"""Typed exceptions for the durable HITL review queue."""


class HitlError(Exception):
    """Base exception for HitlReviewQueue failures."""


class HitlTaskNotFoundError(HitlError):
    """Raised when a requested HITL task_id does not exist."""


class HitlStateTransitionError(HitlError):
    """Raised when attempting an invalid state transition on a resolved task."""


class HitlRevalidationError(HitlError):
    """Raised when human-approved/corrected fiscal fields still fail algebraic proof."""
