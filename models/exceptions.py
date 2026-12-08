"""Custom exception classes used across the system.

Every custom exception inherits from ExamForgeError so routes can catch the
whole family in one place and turn it into a friendly JSON or flash message.
"""


class ExamForgeError(Exception):
    """Base class for all ExamForge errors."""

    status_code = 400

    def __init__(self, message: str, details=None):
        super().__init__(message)
        self.message = message
        self.details = details

    def to_dict(self) -> dict:
        body = {"error": self.message}
        if self.details:
            body["details"] = self.details
        return body


class ValidationError(ExamForgeError):
    """Input failed a validation rule (form, API body or CSV row)."""


class InvalidItemError(ValidationError):
    """An exam item is malformed (missing stem, bad answer, wrong choices)."""


class TOSConstraintError(ValidationError):
    """A table of specifications has weights or totals that do not add up."""


class InsufficientItemsError(ExamForgeError):
    """The bank does not hold enough eligible items to satisfy the TOS."""

    status_code = 409


class DuplicateItemError(ExamForgeError):
    """An item with the same normalized stem already exists."""

    status_code = 409


class NotFoundError(ExamForgeError):
    status_code = 404


class PermissionDeniedError(ExamForgeError):
    status_code = 403


class AuthenticationError(ExamForgeError):
    status_code = 401


class ExternalServiceError(ExamForgeError):
    """An external API (Open Trivia DB, Gemini) failed or timed out."""

    status_code = 502


class TriviaServiceError(ExternalServiceError):
    """Open Trivia DB is unavailable, rate limited or returned no results."""


class AIDraftServiceError(ExternalServiceError):
    """Gemini drafting is not configured or failed."""


class LessonFileError(ValidationError):
    """An uploaded lesson file is the wrong type, too big, empty or unreadable."""


class PipelineError(ExamForgeError):
    """A pipeline stage could not continue."""
