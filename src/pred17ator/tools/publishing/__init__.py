"""pred17ator tools publishing package — X-only publisher adapter.

Public API:
    XPublisher -- X (Twitter) API v2 adapter with honest dry-run and fail-closed live posting.
    CredentialsMissingError -- Raised when live X publishing lacks credentials.
"""

from pred17ator.models.errors import CredentialsMissingError
from pred17ator.tools.publishing.x import XPublisher, XPublisherStub

__all__ = [
    "CredentialsMissingError",
    "XPublisher",
    "XPublisherStub",
]
