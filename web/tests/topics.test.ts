import { afterEach, expect, it } from "vitest";
import type { Source, TopicRow } from "../src/api";
import { kindWord, ordered } from "../src/topic";
import { chosen, groups, line, matches, said, sections } from "../src/topics";
import { changed, dots, look, seen, seenTopic } from "../src/topicseen";
import { dropStorage, storage } from "./helpers";

afterEach(dropStorage);

const row = (id: string, over: Partial<TopicRow> = {}): TopicRow => ({
  id,
  slug: id,
  title: id,
  summary: "",
  sources: 3,
  updated_at: "2026-10-25T10:00:00Z",
  area: "epics",
  starred: false,
  recent: 0,
  created_at: "2026-10-20T10:00:00Z",
  edited_at: "2026-10-25T10:00:00Z",
  opened_at: null,
  ...over,
});

it("groups topics by area in the server's order, no area as Other, last", () => {
  const rows = [
    row("a", { area: "epics" }),
    row("b", { area: "home" }),
    row("c", { area: "epics" }),
    row("d", { area: null }),
  ];
  expect(groups(rows).map(([area, rs]) => [area, rs.map((r) => r.id)])).toEqual([
    ["epics", ["a", "c"]],
    ["home", ["b"]],
    ["Other", ["d"]],
  ]);
  expect(groups([])).toEqual([]);
});

it("filters by every word typed, in the title, summary or area, case aside", () => {
  const r = row("x", { title: "RTEMS IOCs", summary: "Booting over the network", area: "work" });
  expect(matches(r, "")).toBe(true);
  expect(matches(r, "rtems")).toBe(true);
  expect(matches(r, "ioc NETWORK")).toBe(true);
  expect(matches(r, "work")).toBe(true);
  expect(matches(r, "rtems linux")).toBe(false);
});

it("says how many sources and when", () => {
  expect(said(row("x", { sources: 1 }))).toMatch(/^1 source · /);
  expect(said(row("x", { sources: 4 }))).toMatch(/^4 sources · /);
});

it("says what each sort sorts by, then how many sources", () => {
  const r = row("x", { sources: 4, recent: 2 });
  expect(line(r, "active")).toBe("2 new in 30 days · 4 sources");
  expect(line(row("x", { sources: 1 }), "active")).toBe("Nothing new in 30 days · 1 source");
  expect(line(r, "created")).toMatch(/^Created .+ · 4 sources$/);
  expect(line(r, "edited")).toMatch(/^Edited .+ · 4 sources$/);
  expect(line(r, "read")).toBe("Not opened yet · 4 sources");
  expect(line(row("x", { opened_at: "2026-10-26T10:00:00Z" }), "read")).toMatch(/^Read /);
  expect(line(r, "area")).toBe(said(r));
});

it("lifts the starred into Starred under Active alone; the other sorts keep their order", () => {
  const rows = [row("a", { starred: true }), row("b"), row("c", { starred: true, area: null })];
  const ids = (secs: ReturnType<typeof sections>) =>
    secs.map((s) => [s.label, s.items.map((r) => r.id)]);
  expect(ids(sections(rows, "active"))).toEqual([
    ["Starred", ["a", "c"]],
    ["Most active", ["b"]],
  ]);
  expect(ids(sections([row("b")], "active"))).toEqual([["", ["b"]]]); // none starred
  expect(ids(sections(rows, "created"))).toEqual([["", ["a", "b", "c"]]]);
  expect(ids(sections(rows, "read"))).toEqual([["", ["a", "b", "c"]]]);
  expect(ids(sections(rows, "area"))).toEqual([
    ["epics", ["a", "b"]],
    ["Other", ["c"]],
  ]);
});

it("keeps the sort chosen on the device, Active if none or something else", () => {
  const m = storage();
  expect(chosen()).toBe("active");
  m.set("scrap.topics.sort", "read");
  expect(chosen()).toBe("read");
  m.set("scrap.topics.sort", "nonsense");
  expect(chosen()).toBe("active");
});

it("dots the topics new or changed since this device last looked, none the first time", () => {
  const m = storage();
  const before = [row("a"), row("b")];
  expect(seen()).toBeNull();
  expect(changed(before, seen())).toEqual(new Set()); // never looked: no wall of dots
  look(before);
  expect(JSON.parse(m.get("scrap.topics.seen") ?? "")).toEqual({
    a: "2026-10-25T10:00:00Z",
    b: "2026-10-25T10:00:00Z",
  });
  const after = [row("a", { updated_at: "2026-10-26T10:00:00Z" }), row("b"), row("c")];
  expect(changed(after, seen())).toEqual(new Set(["a", "c"]));
  m.set("scrap.topics.seen", "[1]"); // something else kept there: as never looked
  expect(seen()).toBeNull();
  m.set("scrap.topics.seen", "{"); // not JSON
  expect(seen()).toBeNull();
});

it("a look with no topics is a baseline: the first ones made after it have a dot", () => {
  storage();
  look([]);
  expect(seen()).toEqual({});
  expect(changed([row("a")], seen())).toEqual(new Set(["a"]));
  expect(changed([row("a")], {})).toEqual(new Set(["a"]));
});

it("a topic's page shown clears its dot, now and next time", () => {
  const m = storage();
  seenTopic("a", "2026-10-26T10:00:00Z"); // never looked: nothing kept
  expect(m.has("scrap.topics.seen")).toBe(false);
  look([row("a"), row("b")]);
  dots.add("a");
  seenTopic("a", "2026-10-26T10:00:00Z");
  expect(dots.has("a")).toBe(false);
  const after = [row("a", { updated_at: "2026-10-26T10:00:00Z" }), row("b")];
  expect(changed(after, seen())).toEqual(new Set());
});

it("keeps nothing and never throws without storage", () => {
  expect(seen()).toBeNull();
  expect(() => look([row("a")])).not.toThrow();
  expect(() => seenTopic("a", "x")).not.toThrow();
});

it("lists a topic's sources in, then those taken out, each kind in a word", () => {
  const s = (id: string, excluded: number, kind = "note"): Source => ({
    id,
    slug: id,
    title: id,
    kind,
    added_by: "claude",
    added_at: "",
    excluded,
  });
  expect(ordered([s("a", 1), s("b", 0), s("c", 0)]).map((x) => x.id)).toEqual(["b", "c", "a"]);
  expect(kindWord("note")).toBe("Note");
  expect(kindWord("consume")).toBe("Later");
  expect(kindWord("whiteboard")).toBe("Board");
  expect(kindWord("document")).toBe("Doc");
});
