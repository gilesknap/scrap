"""The tools that change kinds and tags: edit_meta and rename_tag."""

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..mcp_page import page_key
from ..store import KINDS, MCP
from .context import Ctx, text
from .limits import (
    AUTHOR,
    MAX_BULK,
    MAX_TAGS,
    WRITE_KINDS,
    BulkLimit,
    DryRun,
)


def register_meta(mcp: MCPServer, ctx: Ctx) -> None:
    """edit_meta and rename_tag."""
    store = ctx.store
    checked = ctx.checked
    changes = ctx.changes
    tag_list = ctx.tag_list

    @mcp.tool()
    def edit_meta(
        pages: Annotated[
            list[str], Field(max_length=MAX_BULK, description="Ids, slugs or page URLs")
        ] = [],  # noqa: B006
        query: Annotated[
            str | None,
            Field(description="Instead of pages: every page this search finds"),
        ] = None,
        kind: Annotated[
            str | None,
            Field(description="note, todo, read, board (whiteboard) or doc (document)"),
        ] = None,
        add_tags: Annotated[list[str], Field(max_length=MAX_TAGS)] = [],  # noqa: B006
        remove_tags: Annotated[list[str], Field(max_length=MAX_TAGS)] = [],  # noqa: B006
        set_tags: Annotated[
            list[str] | None,
            Field(max_length=MAX_TAGS, description="Replace all of its tags"),
        ] = None,
        fields: Annotated[
            dict[str, str | int | float | bool | None] | None,
            Field(
                max_length=MAX_TAGS,
                description=(
                    "Fields to set on every page (null takes one off, not status), "
                    "only these (any other is refused): media_type, status (open, "
                    "in_progress, done, cancelled) of a todo or Later, or a todo's "
                    "due (YYYY-MM-DD) or priority (high, medium, low)"
                ),
            ),
        ] = None,
        public: Annotated[
            bool | None,
            Field(
                description=(
                    "Make the page public (true: one page only; it is published the"
                    " next time the user's app renders it) or private (false: any"
                    " number; taken off the public site at once)"
                )
            ),
        ] = None,
        starred: Annotated[
            bool | None,
            Field(
                description=(
                    "Star a topic page (true), which keeps it at the top of the"
                    " user's Topics screen, or take its star off (false), only when"
                    " the user asks; refused for a page that is not a topic"
                )
            ),
        ] = None,
        dry_run: DryRun = False,
        limit: BulkLimit = 50,
    ) -> dict[str, Any]:
        """Change the kind, tags, fields, star and/or public flag of pages, any page,
        the user's own too: the pages named, or every page a search query finds (refused
        if it finds more than limit). A kind given is fixed (ingest and task boxes no
        longer change it), as when the user picks one, and adds that kind's default
        fields it lacks. Tags:
        add_tags and remove_tags (exact: removing a leaves a/b), or set_tags to
        replace them all. fields: only these, any other name refused: a Later's
        media_type (book, article, film, tv, video, podcast, music or game; its subtype,
        what it is for, follows and is never set on its own), or a todo's or Later's
        status (open, in_progress, done, cancelled: {"status": "done"} ticks a todo
        off, {"status": "open"} reopens it; refused on other kinds), or a todo's due
        (YYYY-MM-DD) or priority (high, medium, low), null clearing one (refused on
        other kinds); the response gives the values they had (fields_was). public:
        only when the user asks; true makes one page public (refused for several:
        one_at_a_time), so anyone with its address can read it, with its tags and
        Claude's write-up and summary, once the user's app publishes it (a tag
        change on a public page is published too, when the app next renders it:
        MCP never publishes, so tell the owner); false makes
        pages private and takes them off the public site at once ("unpublish":
        "pending" if the site could not be reached: scrap finishes it). starred:
        only when the user asks; a topic's star, the user's way of marking the
        topics that matter (the topics tool lists the starred first); refused for
        a page that is not a topic. Nothing
        else changes: not the title, the text or when it was last updated. Each page
        changed is a revision that revert undoes; quick changes to one named page fold
        into one if they change the same things (its kind and tags, or one field).
        A query or several pages is a batch: its revisions share the
        returned batch id, and revert(batch=...) undoes them all at once. All or
        nothing. Try dry_run first for a bulk change."""
        if pages and query is not None:
            raise ToolError("give pages or a query, not both")
        if not pages and query is None:
            raise ToolError("give pages or a query")
        if (
            kind is None
            and not (add_tags or remove_tags or fields)
            and set_tags is None
            and public is None
            and starred is None
        ):
            raise ToolError(
                "nothing to change: give a kind, tags, fields, starred or public"
            )
        if kind is not None and kind not in WRITE_KINDS and kind not in KINDS:
            raise ToolError(f"kind must be one of {WRITE_KINDS} (board is whiteboard)")
        if query is not None:
            hits = checked(store.search, text(query, "query"), limit + 1)
            if len(hits) > limit:
                raise ToolError(
                    f"the query finds more than {limit} pages: narrow it, or raise "
                    f"limit (at most {MAX_BULK})"
                )
            keys = [h["id"] for h in hits]
        else:
            keys = [text(page_key(p), "page") for p in pages]
        found = checked(
            store.edit_meta, keys, AUTHOR, MCP, kind,
            tag_list(add_tags, "a tag"), tag_list(remove_tags, "a tag"),
            None if set_tags is None else tag_list(set_tags, "a tag"), dry_run,
            batch=query is not None,  # else several distinct pages: Store decides
            fields=fields, public=public, starred=starred,
        )  # fmt: skip
        out = changes(found, dry_run)
        if public is False and not dry_run:  # committed: unpublish now
            return ctx.settled(out, [c["id"] for c in found["pages"]])
        return out

    @mcp.tool()
    def rename_tag(
        old: Annotated[str, Field(max_length=200)],
        new: Annotated[str, Field(max_length=200)],
        merge: Annotated[
            bool,
            Field(description="Allow renaming into a tag in use, merging the two"),
        ] = False,
        dry_run: DryRun = False,
        limit: BulkLimit = 50,
    ) -> dict[str, Any]:
        """Rename a tag on every page that has it, and the tags under it (old/x
        becomes new/x), as one batch (revert(batch=...) undoes it). Refused: more than
        limit pages, a new name under the old one (a to a/b), and a new name already
        in use unless merge (renaming back cannot separate merged tags: only reverting
        the batch can). Returns each page's tags before and after."""
        found = checked(
            store.rename_tag, text(old, "old"), text(new, "new"), AUTHOR, MCP,
            dry_run, limit, merge,
        )  # fmt: skip
        return changes(found, dry_run)
