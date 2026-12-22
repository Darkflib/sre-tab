"""Request/response contract for /api/v1 (Phase 0 property).

Phase 1 agents import from these modules and never edit them; a schema
gap is escalated. The auth endpoints have no module here deliberately —
they carry no JSON bodies (redirects and a 204), so there is nothing to
freeze. ``tokens``, ``push``, and ``admin`` are the exception to the shape rather than to the
rule: each is a *new* module for a surface that did not exist in v1, added
whole rather than patched into an existing one, so nothing anybody
compiles against has changed meaning.

Topics and sources are referenced by slug throughout the API surface;
numeric IDs stay internal to the database.
"""

from app.api.v1.schemas.admin import (
    AdminSourceOut,
    AdminSourcesResponse,
    ImportedSource,
    OpmlImportReport,
    RefusedFeed,
    SourceCreate,
    SourcePatch,
)
from app.api.v1.schemas.bookmarks import BookmarkOut, BookmarkPage
from app.api.v1.schemas.common import ErrorResponse
from app.api.v1.schemas.feed import FeedItemOut, FeedPage, FeedSourceRef
from app.api.v1.schemas.health import HealthResponse, ProbeStatus
from app.api.v1.schemas.items import ReadStateOut, ReadStateUpdate
from app.api.v1.schemas.me import MeResponse, PreferencesOut, PreferencesPatch, UserOut
from app.api.v1.schemas.push import PushKeys, PushStatus, PushSubscriptionIn, PushTestResult
from app.api.v1.schemas.sources import SourceOut, SourcesResponse, TopicOut
from app.api.v1.schemas.tokens import (
    ApiTokenCreate,
    ApiTokenCreated,
    ApiTokenList,
    ApiTokenOut,
)

__all__ = [
    "AdminSourceOut",
    "AdminSourcesResponse",
    "ApiTokenCreate",
    "ApiTokenCreated",
    "ApiTokenList",
    "ApiTokenOut",
    "BookmarkOut",
    "BookmarkPage",
    "ErrorResponse",
    "FeedItemOut",
    "FeedPage",
    "FeedSourceRef",
    "HealthResponse",
    "ImportedSource",
    "MeResponse",
    "OpmlImportReport",
    "PreferencesOut",
    "PreferencesPatch",
    "ProbeStatus",
    "PushKeys",
    "PushStatus",
    "PushSubscriptionIn",
    "PushTestResult",
    "ReadStateOut",
    "ReadStateUpdate",
    "RefusedFeed",
    "SourceCreate",
    "SourceOut",
    "SourcePatch",
    "SourcesResponse",
    "TopicOut",
    "UserOut",
]
