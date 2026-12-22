"""Administration: the source catalogue, and OPML in and out of it.

The web half of what ``sre-tab sources`` does, through the same service,
so the two cannot disagree about what may be configured. The guard is on
the *router*: a route added here is an administrator's by default.

An import body is the raw file rather than a multipart form, which would
need a parser this project does not otherwise ship.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import AdminUser, require_admin
from app.api.v1.schemas import (
    AdminSourceOut,
    AdminSourcesResponse,
    ErrorResponse,
    ImportedSource,
    OpmlImportReport,
    RefusedFeed,
    SourceCreate,
    SourcePatch,
)
from app.db.session import get_db
from app.services import opml, source_admin

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])

log = structlog.get_logger(__name__)

_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse, "description": "Not signed in"},
    403: {"model": ErrorResponse, "description": "Not an administrator's signed-in session"},
}
_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorResponse, "description": "No such source"},
}
_CONFLICT: dict[int | str, dict[str, Any]] = {
    409: {"model": ErrorResponse, "description": "The slug or feed URL is already in use"},
}


@contextmanager
def _operator_errors() -> Iterator[None]:
    """The service's refusals as HTTP, message intact: the reader is the
    person who can fix it."""
    try:
        yield
    except source_admin.UnknownSource as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except source_admin.SourceConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except source_admin.OperatorError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    except IntegrityError as exc:
        # Two administrators at once: the check passed and the write lost.
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="The catalogue changed underneath; try again."
        ) from exc


def _view(db: Session, slug: str) -> AdminSourceOut:
    listing = source_admin.list_for_admin(db)
    return next(source for source in listing.sources if source.slug == slug)


@router.get("/sources", response_model=AdminSourcesResponse, responses=_ERRORS)
def list_admin_sources(db: Annotated[Session, Depends(get_db)]) -> AdminSourcesResponse:
    """Every source with its refresh status, and every topic."""
    return source_admin.list_for_admin(db)


@router.post(
    "/sources",
    status_code=status.HTTP_201_CREATED,
    response_model=AdminSourceOut,
    responses={**_ERRORS, **_CONFLICT},
)
def add_source(
    user: AdminUser, body: SourceCreate, db: Annotated[Session, Depends(get_db)]
) -> AdminSourceOut:
    """Add a source. It is fetched on the scheduler's next pass."""
    with _operator_errors():
        source_admin.add_source(
            db,
            slug=body.slug,
            name=body.name,
            feed_url=body.feed_url,
            website_url=body.website_url,
            icon_url=body.icon_url,
            refresh_minutes=body.refresh_minutes,
            topics=body.topics,
        )
        db.commit()
    log.info("admin_source_added", user_id=user.id, source_slug=body.slug)
    return _view(db, body.slug)


@router.patch(
    "/sources/{slug}",
    response_model=AdminSourceOut,
    responses={**_ERRORS, **_NOT_FOUND, **_CONFLICT},
)
def update_source(
    user: AdminUser, slug: str, body: SourcePatch, db: Annotated[Session, Depends(get_db)]
) -> AdminSourceOut:
    """Change the fields given and leave the rest."""
    changes = body.model_dump(exclude_none=True)
    with _operator_errors():
        source_admin.update_source(db, slug, source_admin.SourceChanges(**changes))
        db.commit()
    log.info("admin_source_updated", user_id=user.id, source_slug=slug, fields=sorted(changes))
    return _view(db, slug)


@router.delete(
    "/sources/{slug}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={**_ERRORS, **_NOT_FOUND},
)
def remove_source(user: AdminUser, slug: str, db: Annotated[Session, Depends(get_db)]) -> Response:
    """Delete a source, its stored items, and readers' bookmarks of them.
    Disabling it instead keeps all three."""
    with _operator_errors():
        source_admin.remove_source(db, slug)
        db.commit()
    log.info("admin_source_removed", user_id=user.id, source_slug=slug)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/opml",
    response_class=Response,
    responses={
        **_ERRORS,
        200: {
            "description": "Every source as OPML 2.0",
            "content": {"application/xml": {"schema": {"type": "string"}}},
        },
    },
)
def export_opml(db: Annotated[Session, Depends(get_db)]) -> Response:
    """Download the catalogue as OPML."""
    return Response(
        opml.export_opml(db),
        media_type="application/xml",
        headers={
            "Content-Disposition": f'attachment; filename="{opml.EXPORT_FILENAME}"',
            "Cache-Control": "no-store",
        },
    )


async def _opml_body(request: Request) -> bytes:
    """The request body, abandoned as soon as it is too big."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > opml.MAX_OPML_BYTES:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"The OPML file is larger than {opml.MAX_OPML_BYTES // 1024} KiB.",
            )
    return bytes(body)


@router.post(
    "/opml",
    response_model=OpmlImportReport,
    responses={
        **_ERRORS,
        **_CONFLICT,
        413: {"model": ErrorResponse, "description": "The file is too large"},
        422: {"model": ErrorResponse, "description": "Not a usable OPML file"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/xml": {"schema": {"type": "string"}}},
        }
    },
)
def import_opml(
    user: AdminUser,
    content: Annotated[bytes, Depends(_opml_body)],
    db: Annotated[Session, Depends(get_db)],
    dry_run: Annotated[bool, Query(description="Report only; write nothing")] = False,
) -> OpmlImportReport:
    """Add every feed in an OPML file that is not already configured."""
    with _operator_errors():
        report = opml.import_opml(db, content)
        if dry_run:
            db.rollback()
        else:
            db.commit()
            log.info(
                "admin_opml_imported",
                user_id=user.id,
                added=len(report.added),
                skipped=len(report.skipped),
                refused=len(report.refused),
            )
    return OpmlImportReport(
        added=[ImportedSource.model_validate(entry) for entry in report.added],
        skipped=[ImportedSource.model_validate(entry) for entry in report.skipped],
        refused=[RefusedFeed.model_validate(entry) for entry in report.refused],
        unmatched_labels=report.unmatched_labels,
        dry_run=dry_run,
    )
