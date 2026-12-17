"""Monthly ODMD & EPDK report discovery, extraction, validation, and atomic update pipeline."""


class ReviewRequired(ValueError):
    """Raised when a report has unknown layout, unit/date mismatch, or conflicting values."""


__all__ = ["ReviewRequired"]
