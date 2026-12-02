// The Topics screen (/topics, #261): the topic pages Claude keeps, from the index the server
// makes from data (GET /api/topics, no model call), in the sort chosen (kept on the device):
// Active (the default: the owner's starred topics first, then those with the most sources made
// in the last 30 days), Area (grouped by the top-level tag most common among a topic's
// sources, the biggest group first), or Created, Edited or Read, newest first. Each row: its
// title, its synthesis's lead, a line the sort chose, and its star; a dot on one new or
// changed since this device last looked (kept on the device, as recent searches are). A
// filter box narrows the list as typed. A lazy chunk.
import { api, kept, type TopicRow } from "./api";
import { view } from "./app";
import { byArea, type Section } from "./groups";
import { icon } from "./icons";
import { drawSections } from "./sections";
import { STAR_TIP, setStar, starIcon } from "./star";
import { changed, dots, look, seen } from "./topicseen";
import { empty, h, pageHref, problem, whenShort } from "./ui";
import "./topics.css";

/** The sorts, as the server names them, and as the picker says them. */
export const SORTS = [
  ["active", "Active"],
  ["area", "Area"],
  ["created", "Created"],
  ["edited", "Edited"],
  ["read", "Read"],
] as const;
export type Sort = (typeof SORTS)[number][0];
const SORT = "scrap.topics.sort"; // the sort chosen, on this device only

/** The sort this device chose last (Active if none, or something else is kept). */
export function chosen(): Sort {
  const k = kept(SORT);
  return SORTS.find(([s]) => s === k)?.[0] ?? "active";
}

/** Whether a topic matches what is typed in the filter: every word, in its title, summary or
 * area, case aside. */
export function matches(r: TopicRow, typed: string): boolean {
  const text = `${r.title} ${r.summary} ${r.area ?? ""}`.toLocaleLowerCase();
  return typed
    .toLocaleLowerCase()
    .split(/\s+/)
    .every((w) => text.includes(w));
}

/** The rows by area (groups.ts byArea, as a search for is:topic has them): the biggest area
 * first, no area (Other) last. */
export function groups(rows: TopicRow[]): [string, TopicRow[]][] {
  return byArea(rows).map((s) => [s.label, s.items]);
}

const count = (n: number) => `${n} ${n === 1 ? "source" : "sources"}`;

/** "3 sources · 24 Oct, 10:04" */
export const said = (r: TopicRow) => `${count(r.sources)} · ${whenShort(r.updated_at)}`;

/** A row's last line, as its sort has it: what it is sorted by, then how many sources. */
export function line(r: TopicRow, sort: Sort): string {
  const n = count(r.sources);
  if (sort === "active") {
    const recent = r.recent ? `${r.recent} new in 30 days` : "Nothing new in 30 days";
    return `${recent} · ${n}`;
  }
  if (sort === "created") return `Created ${whenShort(r.created_at)} · ${n}`;
  if (sort === "edited") return `Edited ${whenShort(r.edited_at)} · ${n}`;
  if (sort === "read") {
    const read = r.opened_at ? `Read ${whenShort(r.opened_at)}` : "Not opened yet";
    return `${read} · ${n}`;
  }
  return said(r);
}

/** The rows in sections, as sort draws them (in the server's order): under Active, the
 * starred first, as Starred (none: no headings); under Area, by area; else one list. */
export function sections(rows: TopicRow[], sort: Sort): Section<TopicRow>[] {
  if (sort === "area") return byArea(rows);
  const starred = rows.filter((r) => r.starred);
  if (sort !== "active" || !starred.length) return [{ label: "", items: rows }];
  return [
    { label: "Starred", items: starred },
    { label: "Most active", items: rows.filter((r) => !r.starred) },
  ].filter((s) => s.items.length);
}

/** A row's star: a 48 px ghost button at its end, filled once starred. */
function starButton(r: TopicRow, again: () => void) {
  const b = h(
    "button",
    {
      type: "button",
      className: `ghost star${r.starred ? " on" : ""}`,
      "aria-pressed": String(r.starred),
      "aria-label": `Star ${r.title}`,
      title: STAR_TIP,
    },
    starIcon(),
  );
  b.onclick = () => void setStar(r.id, r.title, !r.starred, again);
  return b;
}

function row(r: TopicRow, fresh: boolean, sort: Sort, again: () => void) {
  return h(
    "li",
    { "data-id": r.id },
    h(
      "a",
      { href: pageHref(r.slug) },
      h(
        "span",
        {},
        h("strong", { dir: "auto" }, r.title),
        r.summary && h("small", { className: "snip", dir: "auto" }, r.summary),
        h("small", {}, line(r, sort)),
      ),
      // At the row's end, by its title; said in words too (its name and tooltip), not by
      // colour alone
      fresh &&
        h("b", {
          className: "new",
          role: "img",
          "aria-label": "new or changed",
          title: "New or changed since you last looked",
        }),
    ),
    starButton(r, again),
  );
}

/** The index in a sort (the server's default, Active, asked for plainly). */
const index = (sort: Sort, signal?: AbortSignal) =>
  api<TopicRow[]>(sort === "active" ? "topics" : `topics?sort=${sort}`, { signal });

/** The Topics screen. */
export async function topics(): Promise<Node> {
  const { signal } = view;
  let rows: TopicRow[];
  let sort = chosen();
  try {
    if (!navigator.onLine) throw new TypeError("offline");
    rows = await index(sort, signal);
  } catch (e) {
    return problem(e);
  }
  if (!rows.length) {
    look(rows); // looked, with none: the first ones made after this have a dot
    return h(
      "section",
      { className: "topics" },
      empty(
        "topic",
        "No topics yet.",
        h(
          "small",
          {},
          "Each week Claude looks across your pages for things they keep coming back to, and makes a topic page for each: what they say about it, citing them.",
        ),
      ),
    );
  }
  // Looked: the dots stay while the app is open (Back from a topic keeps them, but for that
  // one's: page.ts clears it),
  // and next time only what changed after now has one
  for (const id of changed(rows, seen())) dots.add(id);
  look(rows);
  const input = h("input", {
    type: "search",
    value: history.state?.filter ?? "", // as typed when a topic was opened from it
    placeholder: "Filter topics",
    "aria-label": "Filter topics",
    autocomplete: "off",
    enterKeyHint: "search",
  });
  const list = h("div", {});
  const said = h("span", { className: "count", role: "status" }); // how many, as it narrows
  // The topics in Search, grouped by area there too, to narrow or regroup them (as Todos'
  // Refine): a 48 px ghost icon button at the results header's end
  const refine = h(
    "a",
    {
      className: "button ghost act",
      href: `/search?q=${encodeURIComponent("is:topic")}`,
      "aria-label": "Refine in Search: is:topic",
      title: "Refine in Search",
    },
    icon("filter"),
  );
  // The sort: a native picker (the phone's own) over a quiet "Active ▾" at the header's end,
  // beside Refine; chosen, kept on this device and the index asked for again in it
  const pick = h(
    "select",
    { "aria-label": "Sort topics", title: "Sort topics" },
    ...SORTS.map(([s, name]) => h("option", { value: s }, name)),
  );
  pick.value = sort;
  const sortName = h("span", {}, SORTS.find(([s]) => s === sort)?.[1] ?? "");
  const sorter = h("label", { className: "tsort" }, sortName, icon("down"), pick);
  // Asked again: after a sort is chosen, or a star changed (its place may move). Only the
  // latest ask is shown: an earlier one answering late (Created after Read) is dropped
  let asked = 0;
  const again = async () => {
    const mine = ++asked;
    let got: TopicRow[];
    try {
      got = await index(sort, signal);
    } catch (e) {
      if (mine === asked) list.replaceChildren(problem(e));
      return;
    }
    if (mine !== asked) return;
    rows = got;
    draw();
  };
  pick.addEventListener(
    "change",
    () => {
      sort = pick.value as Sort;
      kept(SORT, sort);
      sortName.textContent = SORTS.find(([s]) => s === sort)?.[1] ?? "";
      void again();
    },
    { signal },
  );
  const restar = () => void again();
  const draw = () => {
    const typed = input.value.trim();
    const shown = rows.filter((r) => matches(r, typed));
    said.textContent = typed
      ? `${shown.length} of ${rows.length} topics`
      : `${rows.length} ${rows.length === 1 ? "topic" : "topics"}`;
    if (!shown.length) return list.replaceChildren(empty("search", "No topics match."));
    // Drawn as the search screen's sections are (sections.ts): one trail for the whole
    // screen, so a topic opened from it pages on through the others, in the order shown
    list.replaceChildren(
      ...drawSections(
        sections(shown, sort),
        (r) => row(r, dots.has(r.id), sort, restar),
        "Topics",
        "area",
        false,
      ),
    );
  };
  input.addEventListener(
    "input",
    () => {
      history.replaceState({ ...history.state, filter: input.value }, "");
      draw();
    },
    { signal },
  );
  draw();
  return h(
    "section",
    { className: "topics" },
    h("div", { className: "field-search" }, icon("search"), input),
    h("div", { className: "rhead" }, said, h("span", { className: "acts" }, sorter, refine)),
    list,
  );
}
