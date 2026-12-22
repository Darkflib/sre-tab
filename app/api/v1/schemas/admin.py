"""Bodies for the administrator's source-management routes.

Bounds here are only what keeps a request sane. What a URL, slug, or name
may be is settled in ``app.services.source_admin``, which the CLI goes
through as well.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.api.v1.schemas.common import ApiModel
from app.api.v1.schemas.sources import SourceOut, TopicOut

_Url = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]
_OptionalUrl = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)]
_Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
_Slug = Annotated[str, StringConstraints(min_length=1, max_length=64)]
_Topics = Annotated[list[_Slug], Field(max_length=100)]
_RefreshMinutes = Annotated[int, Field(ge=1, le=43_200)]


class AdminSourceOut(SourceOut):
    last_fetched_at: datetime | None
    last_success_at: datetime | None
    last_error: str | None = Field(description="The latest refresh failure; null once it succeeds")
    consecutive_failures: int
    item_count: int = Field(description="Stored items, deleted with the source")
    bookmark_count: int = Field(description="Readers' bookmarks of those items, deleted with them")


class AdminSourcesResponse(ApiModel):
    sources: list[AdminSourceOut] = Field(description="Every source, disabled ones included")
    topics: list[TopicOut] = Field(description="Every topic, disabled ones included")


class SourceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: _Slug
    name: _Name
    feed_url: _Url
    website_url: _Url
    icon_url: _OptionalUrl | None = None
    refresh_minutes: _RefreshMinutes = 30
    topics: _Topics = Field(default_factory=list)


class SourcePatch(BaseModel):
    """Partial update: absent or null fields are left untouched. An empty
    `icon_url` or `topics` clears it. The slug cannot be changed."""

    model_config = ConfigDict(extra="forbid")

    name: _Name | None = None
    feed_url: _Url | None = None
    website_url: _Url | None = None
    icon_url: _OptionalUrl | None = None
    refresh_minutes: _RefreshMinutes | None = None
    enabled: bool | None = None
    topics: _Topics | None = None


class ImportedSource(ApiModel):
    slug: str
    name: str
    feed_url: str
    topics: list[str]


class RefusedFeed(ApiModel):
    name: str
    feed_url: str
    reason: str


class OpmlImportReport(ApiModel):
    added: list[ImportedSource]
    skipped: list[ImportedSource] = Field(
        description="Feeds already configured, as the existing source; left unchanged"
    )
    refused: list[RefusedFeed]
    unmatched_labels: list[str] = Field(
        description="Folders and categories in the file that name no topic here"
    )
    dry_run: bool = Field(description="True when nothing was written")
