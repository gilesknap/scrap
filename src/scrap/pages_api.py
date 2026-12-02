"""The HTTP routes for capturing and editing pages: captures, the share target, the
recent list, a page, its edits, delete and undelete, and asking Claude to read it.
Registered by app.create_app (add_routes)."""

import json
import re
from typing import Annotated, Any

from fastapi import FastAPI, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse
from pydantic import (
    BaseModel,
    BeforeValidator,
    Field,
    StrictBool,
    StrictInt,
    ValidationError,
)
from starlette.datastructures import UploadFile

from . import enrich
from .api_models import EnrichOffError, Text
from .photos_api import NotImageError
from .publish import Publisher, page_url
from .publish.settings import publish_site
from .store import (
    MAX_FIELDS,
    MAX_TAGS,
    ConflictError,
    InvalidError,
    NotFoundError,
    Store,
    TooLargeError,
    enrich_on,
    new_ulid,
)
from .store.photos import addable
from .uploads import author, mimes, put_files, too_large

SHARED_LINK = re.compile(r"(?:^|\s)(https?://\S+)$")


FIELD_NAME = Annotated[Text, Field(min_length=1, max_length=40)]
# A field's value: flat (None in a PATCH drops it)
# Numbers a browser holds exactly: whole within +-2**53, others finite (1e400 is not)
FIELD_INT = Annotated[StrictInt, Field(ge=-(2**53), le=2**53)]


def _only_float(value: Any) -> Any:
    """Not an int: pydantic would take one past FIELD_INT's range as a float."""
    if not isinstance(value, float):
        raise ValueError("not a decimal number")
    return value


FIELD_FLOAT = Annotated[
    float, BeforeValidator(_only_float), Field(strict=True, allow_inf_nan=False)
]

FIELD = Annotated[Text, Field(max_length=200)] | StrictBool | FIELD_INT | FIELD_FLOAT


class PageEdit(BaseModel):
    base_rev: int | None = None  # needed with a title or body
    title: Text | None = None
    body: Text | None = None
    kind: Text | None = None  # one the user chose: fixed, ingest keeps it
    fields: (
        Annotated[dict[FIELD_NAME, FIELD | None], Field(max_length=MAX_FIELDS)] | None
    ) = None
    tags: Annotated[list[Text], Field(max_length=MAX_TAGS)] | None = None  # all of them
    # The tags the editor started from: Claude's added since are kept, not retired
    tags_shown: Annotated[list[Text], Field(max_length=MAX_TAGS)] | None = None
    # Public pages (ADR 43): true only sets the flag; false unpublishes at once
    public: StrictBool | None = None
    starred: StrictBool | None = None  # a topic's star (refused on other pages)
    # A todo's (null clears one): sent or not tells apart, see todo()
    due: Annotated[Text, Field(max_length=10)] | None = None  # YYYY-MM-DD
    priority: Annotated[Text, Field(max_length=10)] | None = None  # high, medium, low

    def todo(self) -> dict[str, str | None]:
        """The due date and priority sent, null too (it clears one)."""
        return {
            k: getattr(self, k)
            for k in ("due", "priority")
            if k in self.model_fields_set
        }


def page_edit(raw: bytes | str, where: str = "body") -> PageEdit:
    """A PageEdit from JSON, refused (422) as FastAPI refuses a declared body: parsed
    first, so a lone surrogate reaches Text's own check, its errors under where."""
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError) as e:
        pos = getattr(e, "pos", 0)
        raise RequestValidationError([{
            "type": "json_invalid", "loc": (where, pos), "msg": "JSON decode error",
            "input": {},
        }]) from None  # fmt: skip
    try:
        return PageEdit.model_validate(data)
    except ValidationError as e:
        errors = e.errors(include_url=False)
        raise RequestValidationError(
            [{**err, "loc": (where, *err["loc"])} for err in errors]
        ) from None


# PATCH /api/pages/{key} reads its own body (JSON, or multipart with files): its schema
EDIT_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {"schema": PageEdit.model_json_schema()},
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["edit"],
                    "properties": {
                        "edit": {"type": "string", "description": "PageEdit as JSON"},
                        "file": {
                            "type": "array",
                            "items": {"type": "string", "format": "binary"},
                        },
                    },
                }
            },
        },
    }
}


def add_routes(app: FastAPI, store: Store, limit: int, publisher: Publisher) -> None:
    def shown(page: dict[str, Any]) -> dict[str, Any]:
        """A page as the API gives it, with when it was last published (its kept
        copy's; null if it has none) and its public address while it is public."""
        public = bool(page.get("public"))
        return {
            **page,
            "published_at": publisher.published_at(page["id"], page["slug"]),
            "public_url": page_url(page["slug"]) if public else None,
            "site": publish_site(),  # the public site's base URL, or null
        }

    def save(data: dict[str, Any], uploads: list[UploadFile], who: str):
        types = mimes(uploads)
        capture = store.prepare(data, types)  # before writing any file
        saved = store.capture(capture, put_files(store, uploads, types), who)
        if app.state.worker:
            app.state.worker.wake()
        return saved

    @app.post("/api/captures", status_code=201)
    async def capture(request: Request, response: Response) -> dict[str, str]:
        """Save a note, link, photo or file; a retry with the same id returns 200."""
        if int(request.headers.get("content-length") or 0) > limit:
            raise TooLargeError(too_large(limit))
        who = author(request)
        if request.headers.get("content-type", "").startswith("multipart/form-data"):
            async with request.form() as form:  # closes the spooled uploads
                data: dict[str, Any] = {
                    k: v for k, v in form.items() if isinstance(v, str)
                }
                data["tags"] = form.getlist("tags")  # one field per tag
                files = [f for f in form.getlist("file") if isinstance(f, UploadFile)]
                ref, created = await run_in_threadpool(save, data, files, who)
        else:
            try:
                data = await request.json()
            except ValueError:
                raise InvalidError("expected JSON or multipart/form-data") from None
            if not isinstance(data, dict):
                raise InvalidError("expected a JSON object")
            ref, created = await run_in_threadpool(save, data, [], who)
        response.status_code = 201 if created else 200
        return ref

    @app.post("/share", include_in_schema=False)
    async def share(request: Request) -> RedirectResponse:
        """The manifest share target, if the service worker did not catch the POST
        (it normally queues the share itself): save it as a capture now."""
        who = author(request)
        async with request.form() as form:
            fields = {k: v.strip() for k, v in form.items() if isinstance(v, str)}
            title, text, url = (fields.get(k, "") for k in ("title", "text", "url"))
            # As the service worker does: Android sends a link as text after the title
            if not url and (link := SHARED_LINK.search(text)):
                url, text = link[1], text[: link.start()].strip()
            if title and title not in text:
                text = f"{title}\n\n{text}".strip()
            data = {"id": new_ulid(), "text": text, "url": url, "source": "share"}
            files = [
                f for f in form.getlist("files") if isinstance(f, UploadFile) and f.size
            ]
            saved = bool(text or url or files)
            if saved:
                await run_in_threadpool(save, data, files, who)
        # Saved: to Capture saying so, as the service worker's share does (on a computer
        # "/" is Search, but "/?shared=1" is Capture: web/src/home.ts)
        return RedirectResponse("/?shared=1" if saved else "/", 303)

    @app.get("/api/pages")
    def recent(
        limit: int = Query(50, ge=1, le=500),
        kind: str | None = None,
    ) -> list[dict[str, Any]]:
        """Pages, most recently changed first; the trash is left out. Only those of
        one kind, if given (empty: all)."""
        return store.recent(limit, kind or None)

    @app.get("/api/pages/{key}")
    def page(key: str) -> dict[str, Any]:
        """A page by id or slug, with its captures and their files, and whether it
        is public and when it was published (published_at)."""
        return shown(store.page(key))

    @app.get("/api/pinned")
    def pins() -> dict[str, Any] | None:
        """The Pinned page as GET /api/pages/pinned has it, or null while there is none
        (the search screen asks on every visit: a 200, not a 404 in the console)."""
        try:
            return store.page("pinned")
        except NotFoundError:
            return None

    @app.post("/api/pinned")
    def pinned(request: Request) -> dict[str, Any]:
        """The Pinned page (slug pinned): a list of links the search screen shows
        first. Made if there is none (brought back from the trash if it is there),
        so two first pins at once make one; a page already called pinned is it. The
        page as GET /api/pages/pinned has it. Claude does not read it."""
        return store.ensure_pinned(author(request))

    def edited(
        key: str, edit: PageEdit, who: str, uploads: list[UploadFile] | None = None
    ) -> dict[str, Any]:
        if edit.base_rev is None and (edit.title, edit.body) != (None, None):
            raise InvalidError("base_rev is needed to change the title or body")
        blobs = None
        if uploads:
            types = mimes(uploads)
            if not all(addable(t) for t in types):
                raise NotImageError
            if edit.body is None or edit.base_rev is None:
                raise InvalidError("files are sent with the page's text and base_rev")
            # A stale edit stores no file. (One that goes stale while they are written
            # is refused in the transaction below: its files are recorded nowhere, and
            # gc deletes them after its grace period, as any upload nothing refers to.)
            if (rev := store.page(key)["rev"]) != edit.base_rev:
                raise ConflictError(rev)
            blobs = put_files(store, uploads, types)
        page = store.update_page(
            key, edit.base_rev, edit.title, edit.body, who, edit.kind, edit.fields,
            edit.tags, edit.todo(), tags_shown=edit.tags_shown, uploads=blobs,
            public=edit.public, starred=edit.starred,
        )  # fmt: skip
        if blobs and app.state.worker:
            app.state.worker.wake()
        pending = edit.public is False and publisher.settle([page["id"]])  # committed
        page = shown(page)
        if pending:
            page["unpublish"] = "pending"  # the receiver is down: reconcile does it
        return page

    @app.patch("/api/pages/{key}", openapi_extra=EDIT_BODY)
    async def edit(key: str, request: Request) -> dict[str, Any]:
        """Change title and/or body (409 if base_rev is not the current revision),
        and/or the kind, fields, tags, a todo's due date and priority, a topic's
        star (starred) and public (false unpublishes the page at once: "unpublish":
        "pending" if the public site could not be reached, and the next reconcile
        finishes it). JSON, or
        multipart/form-data with the edit as JSON in an edit part and file parts
        (images, PDFs, text and Markdown files): each ⟦image N⟧ or ⟦file N⟧ token in
        body is the Nth file's embed or link, saved as one revision."""
        if int(request.headers.get("content-length") or 0) > limit:
            raise TooLargeError(too_large(limit))
        who = author(request)
        if not request.headers.get("content-type", "").startswith(
            "multipart/form-data"
        ):
            ask = page_edit(await request.body())
            return await run_in_threadpool(edited, key, ask, who)
        async with request.form() as form:  # closes the spooled uploads
            part = form.get("edit")
            if not isinstance(part, str):
                raise InvalidError("expected the edit as JSON in an edit part")
            ask = page_edit(part, "edit")
            files = [f for f in form.getlist("file") if isinstance(f, UploadFile)]
            return await run_in_threadpool(edited, key, ask, who, files)

    @app.delete("/api/pages/{key}", status_code=204)
    def delete(key: str, request: Request) -> None:
        """Move a page to the trash (unpublishing it, if it was published)."""
        page_id = store.page(key)["id"]
        store.delete_page(key, author=author(request))
        publisher.settle([page_id])

    @app.post("/api/pages/{key}/undelete")
    def undelete(key: str, request: Request) -> dict[str, Any]:
        """Bring a page back from the trash."""
        store.delete_page(key, undo=True, author=author(request))
        return shown(store.page(key))  # public as it was: published again on render

    @app.post("/api/pages/{key}/enrich")
    def enrich_page(key: str) -> dict[str, Any]:
        """Ask Claude to read a page now (tags, summary, related pages; a link is
        fetched): queued, and the page returned as it is; 409 while Claude is off."""
        if not enrich_on():
            raise EnrichOffError
        page = enrich.ask(store, key)
        if app.state.worker:
            app.state.worker.wake()
        return page
