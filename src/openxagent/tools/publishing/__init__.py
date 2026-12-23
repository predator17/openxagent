"""openxagent tools publishing package — X-only publisher adapter & OAuth helpers.

Public API:
    XPublisher -- Native async X API v2 adapter with honest dry-run and fail-closed live posting.
    CredentialsMissingError -- Raised when live X publishing lacks credentials.
    XTokenStore / XOAuth2TokenRecord / XWriteAuth / verify_x_credentials -- X OAuth helpers.
"""

from openxagent.models.errors import CredentialsMissingError
from openxagent.tools.publishing.x import XPublisher
from openxagent.tools.publishing.x_oauth import (
    XOAuth2TokenRecord,
    XTokenStore,
    XVerifyResult,
    XWriteAuth,
    build_authorize_url,
    build_oauth1_header,
    exchange_code_for_tokens,
    generate_pkce_pair,
    refresh_oauth2_tokens,
    resolve_x_write_auth,
    verify_x_credentials,
)

__all__ = [
    "CredentialsMissingError",
    "XOAuth2TokenRecord",
    "XPublisher",
    "XTokenStore",
    "XVerifyResult",
    "XWriteAuth",
    "build_authorize_url",
    "build_oauth1_header",
    "exchange_code_for_tokens",
    "generate_pkce_pair",
    "refresh_oauth2_tokens",
    "resolve_x_write_auth",
    "verify_x_credentials",
]
