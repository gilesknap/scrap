"""Starred topics and the Topics screen's sorts (migration 0023): the owner's star,
set through PATCH and edit_meta as a metadata revision that revert undoes, only on a
topic; when the PWA last opened a topic (POST .../viewed, never MCP read); and
GET /api/topics?sort= and the MCP topics tool's sort."""

from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from scrap import viewed
from scrap.app import create_app
from scrap.store import InvalidError, Store, new_ulid, now, topics, transaction
from scrap.store.db import BASELINE, connect, create_baseline, latest, migrate
from test_mcp import ok, refused


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "data")
    s.migrate()
    return s


@pytest.fixture(autouse=True)
def forget():
    viewed.clear()
    yield
    viewed.clear()


def ago(days: float) -> str:
    then = datetime.now(UTC) - timedelta(days=days)
    return then.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def note(store, text="Notes\nx", made_days_ago: float | None = None) -> str:
    c = store.prepare({"id": new_ulid(), "text": text}, [])
    page_id = store.capture(c, [], "me")[0]["page_id"]
    if made_days_ago is not None:
        with store.connect() as conn, transaction(conn):
            conn.execute(
                "UPDATE page SET created_at = ? WHERE id = ?",
                (ago(made_days_ago), page_id),
            )
    return page_id


def topic(store, title, sources=(), made_days_ago: float = 0) -> str:
    with store.connect() as conn, transaction(conn):
        key = topics.topic_key(title)
        page_id = topics.create(conn, title, key, key, "claude", ago(made_days_ago))
        assert page_id
        topics.add_sources(conn, page_id, list(sources), "claude", now())
    return page_id


def starred(store, page_id) -> int:
    with store.connect() as conn:
        return topics.starred(conn, page_id)


def titles(rows) -> list[str]:
    return [r["title"] for r in rows]


def test_0023_adds_the_star_and_opened_at(tmp_path):
    path = tmp_path / "old.db"
    with closing(connect(path)) as conn:
        create_baseline(conn)
        conn.execute(
            "INSERT INTO page (id, slug, title, created_at, updated_at)"
            " VALUES ('P', 'p', 'P', 't', 't')"
        )
        conn.execute("INSERT INTO topic VALUES ('P', 'p', 't')")
        conn.commit()
        assert conn.execute("PRAGMA user_version").fetchone()[0] == BASELINE
    migrate(path)
    with closing(connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == latest()
        row = conn.execute("SELECT starred, opened_at FROM topic").fetchone()
        assert tuple(row) == (0, None)
        with pytest.raises(Exception, match="CHECK"):
            conn.execute("UPDATE topic SET starred = 2")


def test_patch_stars_a_topic_as_a_revision_revert_undoes(store):
    t = topic(store, "Queues")
    out = store.update_page(t, None, None, None, "me", starred=True)
    assert out["topic"]["starred"] is True and starred(store, t) == 1
    (rev,) = store.revisions(t)["meta"]
    assert (rev["starred_before"], rev["starred_after"]) == (False, True)
    store.revert_meta(rev["id"], "me", "web")
    assert starred(store, t) == 0


def test_only_a_topic_is_starred(store):
    p = note(store)
    with pytest.raises(InvalidError, match="only a topic"):
        store.update_page(p, None, None, None, "me", starred=True)
    with pytest.raises(InvalidError, match="only a topic"):
        store.edit_meta([p], "me", "mcp", starred=True, dry_run=True)
    assert "only a topic" in refused(store, "edit_meta", pages=[p], starred=True)


def test_edit_meta_stars_over_mcp_and_a_tag_revert_keeps_the_star(store):
    t = topic(store, "Queues")
    dry = ok(store, "edit_meta", pages=[t], starred=True, dry_run=True)
    assert starred(store, t) == 0 and dry  # a dry run saves nothing
    ok(store, "edit_meta", pages=[t], starred=True)
    assert starred(store, t) == 1
    ok(store, "edit_meta", pages=[t], add_tags=["work"])
    star_rev, tag_rev = sorted(store.revisions(t)["meta"], key=lambda r: r["id"])
    assert tag_rev["tags_after"] == ["work"]  # a change of its own: not folded
    store.revert_meta(tag_rev["id"], "me", "web")
    assert starred(store, t) == 1  # undoing the tag leaves the star
    store.revert_meta(star_rev["id"], "me", "web")
    assert starred(store, t) == 0


def test_active_lifts_the_starred_then_counts_recently_made_sources(store):
    fresh = [note(store, f"Fresh {i}\nx", made_days_ago=i + 1) for i in range(3)]
    old = [note(store, f"Old {i}\nx", made_days_ago=90) for i in range(5)]
    busy = topic(store, "Busy", fresh[:2] + old)  # 2 recent (7 sources)
    topic(store, "Quiet", old)  # none recent, however many sources
    newer = topic(store, "Newer", fresh[:1])  # 1 recent, made 1 day ago
    topic(store, "Older", fresh[1:2])  # 1 recent, made 2 days ago
    star = topic(store, "Starred one", old[:1])
    store.update_page(star, None, None, None, "me", starred=True)
    with store.connect() as conn:
        rows = topics.index(conn)
    assert titles(rows) == ["Starred one", "Busy", "Newer", "Older", "Quiet"]
    by = {r["id"]: r for r in rows}
    assert by[busy]["recent"] == 2 and by[busy]["sources"] == 7
    assert by[newer]["newest"] == by[busy]["newest"]  # the same newest page


def test_the_other_sorts_keep_the_starred_in_order(store):
    a = topic(store, "Alpha", made_days_ago=3)
    b = topic(store, "Beta", made_days_ago=1)
    c = topic(store, "Gamma", made_days_ago=2)
    store.update_page(a, None, None, None, "me", starred=True)
    with store.connect() as conn, transaction(conn):
        topics.opened(conn, c, ago(0.5))
        topics.opened(conn, a, ago(1))
        conn.execute("UPDATE page SET updated_at = ? WHERE id = ?", (ago(0.1), b))
    with store.connect() as conn:
        assert titles(topics.index(conn, "created")) == ["Beta", "Gamma", "Alpha"]
        assert titles(topics.index(conn, "read")) == ["Gamma", "Alpha", "Beta"]
        assert titles(topics.index(conn, "edited"))[0] == "Beta"
        assert titles(topics.index(conn, "area")) == ["Alpha", "Beta", "Gamma"]
        assert titles(topics.index(conn))[0] == "Alpha"  # active: starred first
        with pytest.raises(InvalidError, match="sort"):
            topics.index(conn, "nope")


def test_starring_is_not_an_edit(store):
    t = topic(store, "Queues", made_days_ago=5)
    with store.connect() as conn:
        (before,) = topics.index(conn)
    store.update_page(t, None, None, None, "me", starred=True)
    with store.connect() as conn:
        (after,) = topics.index(conn)
    assert after["edited_at"] == before["edited_at"] and after["starred"] is True


def test_the_pwa_opening_a_topic_records_it_and_mcp_read_does_not(store, tmp_path):
    t = topic(store, "Queues")
    p = note(store)
    ok(store, "read", page=t)
    with store.connect() as conn:
        (row,) = topics.index(conn)
    assert row["opened_at"] is None
    with TestClient(create_app(tmp_path / "data")) as client:
        assert client.post(f"/api/pages/{t}/viewed").status_code == 204
        when = viewed.last()[1]  # type: ignore[index]
        assert client.post(f"/api/pages/{p}/viewed").status_code == 204  # not a topic
        (row,) = client.get("/api/topics", params={"sort": "read"}).json()
        assert row["opened_at"] == when
        assert client.get("/api/topics", params={"sort": "nope"}).status_code == 422
        out = client.patch(f"/api/pages/{t}", json={"starred": True})
        assert out.status_code == 200 and out.json()["topic"]["starred"] is True
        assert (
            client.patch(f"/api/pages/{p}", json={"starred": True}).status_code == 422
        )


def test_viewing_a_page_that_is_not_a_topic_writes_nothing(
    store, tmp_path, monkeypatch
):
    t, p = topic(store, "Queues"), note(store)
    writes: list[str] = []
    monkeypatch.setattr(
        topics, "opened", lambda conn, page_id, when: writes.append(page_id)
    )
    with TestClient(create_app(tmp_path / "data")) as client:
        assert client.post(f"/api/pages/{p}/viewed").status_code == 204
        assert writes == []  # no write transaction for an ordinary page
        assert client.post(f"/api/pages/{t}/viewed").status_code == 204
        assert writes == [t]


def test_the_mcp_topics_tool_sorts(store):
    topic(store, "Alpha", made_days_ago=2)
    b = topic(store, "Beta", made_days_ago=1)
    ok(store, "edit_meta", pages=[b], starred=True)
    out = ok(store, "topics")["results"]
    assert titles(out) == ["Beta", "Alpha"] and out[0]["starred"] is True
    assert {"recent", "created_at", "edited_at", "opened_at"} <= out[0].keys()
    assert titles(ok(store, "topics", sort="area")["results"]) == ["Alpha", "Beta"]
