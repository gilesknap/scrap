-- Starred topics and when a topic was last opened (#261 follow-up): the owner's star
-- keeps a topic at the top of the Topics screen's Active sort, and its changes are part
-- of each metadata revision (revert undoes them), as the public flag's are. opened_at is
-- when the PWA last showed the topic (POST /api/pages/{key}/viewed), on any device; MCP
-- reads never set it. Not a revision: it is not the owner's data.
ALTER TABLE topic ADD COLUMN starred INTEGER NOT NULL DEFAULT 0 CHECK (starred IN (0, 1));
ALTER TABLE topic ADD COLUMN opened_at TEXT;

ALTER TABLE page_meta_rev ADD COLUMN starred_before INTEGER NOT NULL DEFAULT 0
    CHECK (starred_before IN (0, 1));
ALTER TABLE page_meta_rev ADD COLUMN starred_after INTEGER NOT NULL DEFAULT 0
    CHECK (starred_after IN (0, 1));
