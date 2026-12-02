"""Claude's topic pages (#261), as stored: which pages are topics, their sources, the
owner's star on one, when the PWA last opened one, and the index of them all.

A topic is a real page (kind document) marked by a row in topic; its body is the
owner's notes, and Claude's synthesis is its write-up (store.writeups). Its sources
(topic_source) are the synthesis's inputs; one the owner excluded stays, excluded, so
discovery never adds it again. A topic in the trash keeps its key, so discovery never
makes it again: the trash is the veto. These run on an open connection; the callers
own the transaction.
"""

import json
import re
import sqlite3
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any

from .constants import REV_INSERT
from .errors import InvalidError
from .helpers import new_ulid
from .roles import IS_TOPIC

NOT_KEY = re.compile(r"[^\w]+|_+")  # what a key keeps: letters and digits, else -
MAX_KEY = 80
# The Topics screen's sorts (index); active is the default
SORTS = ("active", "area", "created", "edited", "read")
RECENT_DAYS = 30  # active: the sources whose pages were made in these last days


def _rows(conn: sqlite3.Connection, sql: str, *args: Any) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(sql, args)]  # below db: as db._rows


def topic_key(name: str) -> str:
    """A topic's key: its name in lower case (NFKC), each run of anything but letters
    and digits one -, at most MAX_KEY characters; "RTEMS IOCs" is rtems-iocs."""
    text = unicodedata.normalize("NFKC", name).casefold()
    return NOT_KEY.sub("-", text).strip("-")[:MAX_KEY].strip("-")


def key_of(conn: sqlite3.Connection, page_id: str) -> str | None:
    """A topic page's key, else None."""
    row = conn.execute("SELECT key FROM topic WHERE page_id = ?", (page_id,)).fetchone()
    return row[0] if row else None


def create(
    conn: sqlite3.Connection, title: str, key: str, slug: str, author: str, stamp: str
) -> str | None:
    """A new topic page (kind document, chosen; an empty body: the owner's notes) and
    its topic row; its id. None if a topic has that key already (in the trash too)."""
    if conn.execute("SELECT 1 FROM topic WHERE key = ?", (key,)).fetchone():
        return None
    page_id = new_ulid()
    conn.execute(
        "INSERT INTO page (id, slug, title, body, kind, kind_fixed, fields, created_at,"
        " updated_at, made_by)"
        " VALUES (?, ?, ?, '', 'document', 1, '{}', ?, ?, 'topic')",
        (page_id, slug, title, stamp, stamp),
    )
    conn.execute(REV_INSERT, (page_id, 1, title, "", author, "web", stamp))
    conn.execute(
        "INSERT INTO topic (page_id, key, created_at) VALUES (?, ?, ?)",
        (page_id, key, stamp),
    )
    return page_id


def add_sources(
    conn: sqlite3.Connection,
    topic_id: str,
    page_ids: list[str],
    added_by: str,
    stamp: str,
) -> int:
    """Add pages (not in the trash, not topics) to a topic's sources; one there
    already, or excluded by the owner, is left as it is. How many were added."""
    cur = conn.executemany(
        "INSERT INTO topic_source (topic_id, page_id, added_by, added_at, changed_at)"
        " SELECT ?, p.id, ?, ?, ? FROM page p WHERE p.id = ?"
        f" AND p.deleted_at IS NULL AND NOT {IS_TOPIC.format(p='p')}"
        " ON CONFLICT DO NOTHING",
        [(topic_id, added_by, stamp, stamp, p) for p in page_ids],
    )
    return cur.rowcount


def include(conn: sqlite3.Connection, topic_id: str, page_id: str, stamp: str) -> bool:
    """The owner puts an excluded source back into a topic (undoing the ✕). Whether
    it was one excluded."""
    cur = conn.execute(
        "UPDATE topic_source SET excluded = 0, changed_at = ?"
        " WHERE topic_id = ? AND page_id = ? AND excluded = 1",
        (stamp, topic_id, page_id),
    )
    return cur.rowcount > 0


def touch(conn: sqlite3.Connection, page_id: str, stamp: str) -> None:
    """A page is back from the trash: each topic it is a source of is due again (its
    memberships' changed_at), so the synthesis sees it."""
    conn.execute(
        "UPDATE topic_source SET changed_at = ? WHERE page_id = ?", (stamp, page_id)
    )


def exclude(conn: sqlite3.Connection, topic_id: str, page_id: str, stamp: str) -> bool:
    """The owner takes a source out of a topic: kept, excluded, so discovery never adds
    it again. Whether it was a source still in."""
    cur = conn.execute(
        "UPDATE topic_source SET excluded = 1, changed_at = ?"
        " WHERE topic_id = ? AND page_id = ? AND excluded = 0",
        (stamp, topic_id, page_id),
    )
    return cur.rowcount > 0


def sources(
    conn: sqlite3.Connection, topic_id: str, excluded: bool = False
) -> list[dict[str, Any]]:
    """A topic's sources not in the trash, first added first: id, slug, title, kind,
    added_by, added_at and excluded; with excluded, those the owner took out too."""
    return _rows(
        conn,
        "SELECT p.id, p.slug, p.title, p.kind, s.added_by, s.added_at,"
        " s.excluded FROM topic_source s JOIN page p ON p.id = s.page_id"
        " WHERE s.topic_id = ? AND p.deleted_at IS NULL AND (? OR s.excluded = 0)"
        " ORDER BY s.added_at, p.created_at, p.id",
        topic_id, excluded,
    )  # fmt: skip


def of_page(conn: sqlite3.Connection, page_id: str) -> list[dict[str, Any]]:
    """The topics (not in the trash) a page is a source of, by title: id, slug,
    title."""
    return _rows(
        conn,
        "SELECT p.id, p.slug, p.title FROM topic_source s"
        " JOIN page p ON p.id = s.topic_id WHERE s.page_id = ?"
        " AND s.excluded = 0 AND p.deleted_at IS NULL"
        " ORDER BY p.title COLLATE NOCASE, p.id",
        page_id,
    )  # fmt: skip


def every(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Every topic, the trash's too (their keys are vetoes): id, key, title, trashed,
    its sources in (their ids, excluded or trashed ones left out) and those the
    owner excluded (excluded: their ids, trashed ones too)."""
    rows = _rows(
        conn,
        "SELECT p.id, t.key, p.title, p.deleted_at IS NOT NULL AS trashed,"
        " (SELECT json_group_array(s.page_id) FROM topic_source s"
        "  JOIN page q ON q.id = s.page_id WHERE s.topic_id = p.id"
        "  AND s.excluded = 0 AND q.deleted_at IS NULL) AS sources,"
        " (SELECT json_group_array(s.page_id) FROM topic_source s"
        "  WHERE s.topic_id = p.id AND s.excluded = 1) AS excluded"
        " FROM topic t JOIN page p ON p.id = t.page_id ORDER BY t.created_at, p.id",
    )
    return [
        {
            **r,
            "sources": json.loads(r["sources"]),
            "excluded": json.loads(r["excluded"]),
        }
        for r in rows
    ]


def area(tagged: list[tuple[str, str]]) -> str | None:
    """The top-level tag most common among some pages' tags, (page, tag) pairs: each
    page counts a top-level tag once (a/b and a/c are one a), ties by name; None if
    they have none."""
    counts: dict[str, int] = {}
    for top in {(page, tag.split("/", 1)[0]) for page, tag in tagged}:
        counts[top[1]] = counts.get(top[1], 0) + 1
    return min(counts, key=lambda t: (-counts[t], t)) if counts else None


def starred(conn: sqlite3.Connection, page_id: str) -> int:
    """Whether a page is a starred topic (1), else 0 (also a page not a topic)."""
    row = conn.execute(
        "SELECT starred FROM topic WHERE page_id = ?", (page_id,)
    ).fetchone()
    return row[0] if row else 0


def check_star(conn: sqlite3.Connection, page_id: str, slug: str) -> None:
    """Only a topic is starred: InvalidError for any other page."""
    if key_of(conn, page_id) is None:
        raise InvalidError(f"{slug}: only a topic page is starred")


def set_star(conn: sqlite3.Connection, page_id: str, on: int) -> None:
    """Star a topic (1) or take its star off (0); the caller records the revision."""
    conn.execute("UPDATE topic SET starred = ? WHERE page_id = ?", (on, page_id))


def opened(conn: sqlite3.Connection, page_id: str, stamp: str) -> None:
    """The PWA showed a page: if it is a topic, it was last opened at stamp (the Read
    sort). Not a revision, and not the page's updated_at."""
    conn.execute("UPDATE topic SET opened_at = ? WHERE page_id = ?", (stamp, page_id))


def _since(days: int) -> str:
    """The time days ago, as store.now writes times."""
    then = datetime.now(UTC) - timedelta(days=days)
    return then.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _ordered(rows: list[dict[str, Any]], sort: str) -> list[dict[str, Any]]:
    """The rows in sort's order (SORTS): active, the starred first, then those with
    the most recent sources, the newest of them first; area, grouped by area, the
    biggest first, those with none last; created, edited and read, the newest first
    (never opened last). By title within each. Only active lifts the starred out of
    order. (Python's sort is stable, reversed too: each pass keeps the last's order
    among its ties, and "" sorts a missing time last.)"""
    rows = sorted(rows, key=lambda r: (r["title"].casefold(), r["id"]))
    if sort == "area":
        size: dict[str | None, int] = {}
        for r in rows:
            size[r["area"]] = size.get(r["area"], 0) + 1
        rows.sort(key=lambda r: (r["area"] is None, -size[r["area"]], r["area"] or ""))
    elif sort == "active":
        rows.sort(key=lambda r: r["newest"] or "", reverse=True)
        rows.sort(key=lambda r: (r["starred"], r["recent"]), reverse=True)
    else:
        field = {"created": "created_at", "edited": "edited_at", "read": "opened_at"}
        rows.sort(key=lambda r: r[field[sort]] or "", reverse=True)
    return rows


def index(conn: sqlite3.Connection, sort: str = "active") -> list[dict[str, Any]]:
    """The topics (not in the trash), made from data with no model call: id, slug,
    title, summary (its synthesis's lead, '' before one), sources (how many are in),
    updated_at (its synthesis's, else the page's), area (the top-level tag most
    common among its sources' tags, None if they have none), starred (the owner's
    star), created_at (the topic's), edited_at (the later of its notes' last edit
    and its synthesis), opened_at (when the PWA last showed it, None if never),
    recent (how many of its sources' pages were made in the last RECENT_DAYS days)
    and newest (when the newest of those was made, None if none). In sort's order
    (_ordered); InvalidError for a sort not in SORTS."""
    if sort not in SORTS:
        raise InvalidError(f"sort must be one of {SORTS}")
    rows = _rows(
        conn,
        "SELECT p.id, p.slug, p.title, coalesce(w.summary, '') AS summary,"
        " coalesce(w.created_at, p.updated_at) AS updated_at,"
        " t.starred, t.created_at, t.opened_at,"
        " max(p.updated_at, coalesce(w.created_at, '')) AS edited_at,"
        " (SELECT count(*) FROM topic_source s JOIN page q ON q.id = s.page_id"
        "  WHERE s.topic_id = p.id AND s.excluded = 0 AND q.deleted_at IS NULL)"
        " AS sources,"
        " (SELECT count(*) FROM topic_source s JOIN page q ON q.id = s.page_id"
        "  WHERE s.topic_id = p.id AND s.excluded = 0 AND q.deleted_at IS NULL"
        "  AND q.created_at >= ?) AS recent,"
        " (SELECT max(q.created_at) FROM topic_source s JOIN page q ON q.id = s.page_id"
        "  WHERE s.topic_id = p.id AND s.excluded = 0 AND q.deleted_at IS NULL"
        "  AND q.created_at >= ?) AS newest,"
        " (SELECT json_group_array(json_array(s.page_id, g.tag))"
        "  FROM topic_source s JOIN page q ON q.id = s.page_id"
        "  JOIN tag g ON g.page_id = s.page_id"
        "  WHERE s.topic_id = p.id AND s.excluded = 0 AND q.deleted_at IS NULL)"
        " AS tags"
        " FROM topic t JOIN page p ON p.id = t.page_id"
        " LEFT JOIN writeup w ON w.page_id = p.id"
        " WHERE p.deleted_at IS NULL",
        _since(RECENT_DAYS), _since(RECENT_DAYS),
    )  # fmt: skip
    for r in rows:
        r["area"] = area([(p, t) for p, t in json.loads(r.pop("tags"))])
        r["starred"] = bool(r["starred"])
    return _ordered(rows, sort)


def areas(conn: sqlite3.Connection) -> dict[str, str | None]:
    """Each topic's area (as index has it), by id, in the order index shows them."""
    return {row["id"]: row["area"] for row in index(conn, "area")}
