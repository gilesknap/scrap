// Calls to the scrap JSON API (docs/reference/api.md).
import type { Item } from "./queue";

export interface Ingest {
  state: "queued" | "processing" | "done" | "failed" | "paused";
  failures: number;
  error: string | null;
  text: string | null;
  description: string | null;
  image_kind: string | null;
  drawing: {
    id: number;
    version: number;
    producer: string;
    width: number | null; // its frame: the photo as sent to Claude
    height: number | null;
  } | null;
}
/** A PDF's or text file's ingest (#234): its text read locally, for search. The text itself
 * is not sent; searchable says whether there is any. */
export interface FileIngest {
  state: "queued" | "processing" | "done" | "failed"; // never paused
  failures: number;
  error: string | null;
  kind: "pdf" | "text";
  pages: number | null; // a PDF's, once read
  pages_read: number | null;
  truncated: boolean;
  text_chars: number;
  searchable: boolean;
}
export interface FileRef {
  sha256: string;
  mime: string;
  size: number;
  filename: string | null;
  // photos: what Claude made of it; PDFs and text files: their text read for search (null:
  // never queued)
  ingest?: Ingest | FileIngest | null;
  guidance?: string | null; // an image's: the owner's for its next reading (#538)
}
/** A file's photo ingest (what Claude made of it): an image's only, never a PDF's or a text
 * file's (a FileIngest has a kind); null if it has none. */
export const photoIngest = (f: FileRef): Ingest | null =>
  f.mime.startsWith("image/") && f.ingest && !("kind" in f.ingest) ? f.ingest : null;
export interface Queue {
  enabled: boolean;
  paused: boolean;
  reason: string | null;
  paused_until: string | null;
}
export interface Summary {
  id: string;
  slug: string;
  title: string;
  kind: string;
  fields: Record<string, string | number | boolean>; // e.g. a todo's status: open, done...
  created_at: string;
  updated_at: string;
  thumb: string | null;
  due?: string | null; // a todo's: YYYY-MM-DD
  priority?: string | null; // a todo's: high, medium or low
  tasks?: { done: number; total: number }; // its task boxes: ticked, and in all
}
/** A board page's current write-up (writeup.ts). */
export interface CurrentWriteup {
  producer: string; // the model that wrote it
  created_at: string;
  prompt_version: string;
  summary: string;
  text: string; // Markdown, its links [[slug]]
  guidance: string | null; // the owner's guidance it was written with
  links?: string[]; // the slugs of the pages it links that exist
  titles?: Record<string, string>; // their titles, by slug (#508)
}
/** A board page's write-up: Claude's explanation, apart from the text (#256). */
export interface Writeup {
  board: boolean; // a whiteboard or diagram page: one can be written
  topic?: boolean; // a topic page: its synthesis (#261)
  image?: boolean; // any other page with an image: one can be asked for (#453)
  on: boolean; // Claude is on
  guidance: string | null; // the owner's, for the next one
  state: "queued" | "processing" | "done" | "failed" | "paused" | null;
  error: string | null;
  outdated?: boolean; // the current one is older than the page or the prompt (#262)
  current: CurrentWriteup | null;
}
export interface Page extends Summary {
  kind_fixed: number; // 1: the user chose the kind
  made_by?: "human" | "claude" | "topic" | "gc"; // who made it (store/roles.py)
  body: string;
  rev: number;
  tags: string[];
  captures: { id: string; url: string | null; source: string; author?: string; blobs: FileRef[] }[];
  removed?: string[]; // files an earlier revision's text embedded and this one doesn't
  titles?: Record<string, string>; // the titles of the pages its text links to, by slug (#508)
  model_tags?: string[]; // its tags Claude added (enrich.ts)
  related?: { id: string; slug: string; title: string; kind: string; via: string }[];
  enrich?: {
    on: boolean; // Claude reads text pages
    state: "queued" | "processing" | "done" | "failed" | "paused" | null;
    error: string | null;
    reason?: string | null; // why the queue is paused (state "paused")
    summary: string | null;
  } | null;
  writeup?: Writeup | null; // a board page's, or a topic's synthesis (writeup.ts)
  topics?: PageRef[]; // the topics it is a source of (#261)
  topic?: { key: string; starred: boolean; sources: Source[] } | null; // set on a topic page
  // Public pages (#497, docs/reference/public-site.md): on the public site; when it was last
  // published there (null: never, or not since it was made public); public_url its address
  // there and site the site's (both null without SCRAP_PUBLISH_SITE)
  public?: boolean;
  published_at?: string | null;
  public_url?: string | null;
  site?: string | null; // the public site's address (SCRAP_PUBLISH_SITE), or null
  unpublish?: "pending"; // a PATCH that made it private while the public site was down
}
/** A public page, as GET /api/public lists them (#497). */
export interface PublicPage {
  id: string;
  slug: string;
  title: string;
  published_at: string | null; // null: public, never published
}
/** What PUT /api/pages/{key}/published answers (#497). */
export interface Published {
  url: string | null; // the page on the public site (null: no SCRAP_PUBLISH_SITE)
  published_at: string;
  files: number;
  derived?: "pending"; // the home page, tag pages and search are pushed later
}
/** A link to a page. */
interface PageRef {
  id: string;
  slug: string;
  title: string;
}
/** One of a topic's sources (topic.ts): excluded 1 when the owner took it out. */
export interface Source extends PageRef {
  kind: string;
  added_by: string;
  added_at: string;
  excluded: number;
}
/** A row of the topics index (GET /api/topics?sort=), in the sort's order. */
export interface TopicRow extends PageRef {
  summary: string; // its synthesis's lead ("" before one)
  sources: number; // how many are in
  updated_at: string; // its synthesis's time, else the page's
  area: string | null; // the top-level tag most common among its sources
  starred: boolean; // the owner's star: first under the Active sort
  recent: number; // how many of its sources' pages were made in the last 30 days
  created_at: string; // the topic's
  edited_at: string; // the later of its notes' last edit and its synthesis
  opened_at: string | null; // when the app last showed it, on any device (null: never)
}
export interface Hit
  extends Pick<
    Summary,
    | "id"
    | "slug"
    | "title"
    | "kind"
    | "fields"
    | "updated_at"
    | "thumb"
    | "due"
    | "priority"
    | "tasks"
  > {
  snippet: string;
  topic?: boolean; // a topic page (#261): labelled in the results
  tags: string[]; // for group:tag
  area?: string | null; // a topic's area, as GET /api/topics has it (group:area)
}

/** An error's detail as text: a string as is; a validation list's first "field: msg". */
const say = (d: unknown): string | undefined => {
  const m = (Array.isArray(d) ? d[0] : d) as { loc?: string[]; msg?: string } | undefined;
  return typeof d === "string" ? d : m?.msg && [...(m.loc ?? []).slice(1), m.msg].join(": ");
};

export class ApiError extends Error {
  constructor(
    public status: number,
    // error: the server's code for it, where it gives one (409 stale, 422 stale_tags, ...)
    public body: { detail?: unknown; error?: string; rev?: number; version?: number | null },
  ) {
    super(say(body.detail) ?? `HTTP ${status}`);
  }
}

/** The login in front of scrap (an oauth2-proxy, Cloudflare Access) has expired: the API
 * answered with a redirect to its sign-in. scrap's own API never redirects, so a redirect is
 * the proxy's; followed, it would reach the sign-in on another site, which the browser refuses
 * (CORS), and look like "can't reach the server". Not an ApiError: nothing reached scrap, so
 * whatever was being done is kept, as when offline, to be tried again after logging in. */
export class LoginExpired extends Error {
  constructor() {
    super("your login has expired");
  }
}

/** Ticks up as a change (a PATCH, POST, DELETE) starts and again as it ends. A refresh that
 * began at one value and ends at another overlapped a change: what it read may be from before
 * it, so it must not be drawn over the change (a tick shown, then undone). */
let writes = 0;
let inflight = 0;
/** A stamp for a read: compare it before and after (`stamp !== writeClock()`) and a change
 * began, ended or was under way meanwhile, so what was read may predate it. NaN while a change
 * is in flight, and NaN equals nothing. */
export const writeClock = () => (inflight ? Number.NaN : writes);

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  if (init?.method) {
    writes++;
    inflight++;
  }
  let r: Response;
  try {
    r = await fetch(`/api/${path}`, { redirect: "manual", ...init });
  } finally {
    if (init?.method) {
      writes++;
      inflight--;
    }
  }
  if (r.type === "opaqueredirect") throw new LoginExpired();
  if (!r.ok) throw new ApiError(r.status, await r.json().catch(() => ({})));
  if (init?.method) dispatchEvent(new Event("scrap:wrote")); // a change: e.g. the Todos badge
  return (r.status === 204 ? null : await r.json()) as T;
}

/** Tick a page off (or not): its status field only, no new revision. */
export const setStatus = (id: string, status: string) =>
  api<Page>(`pages/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ fields: { status } }),
  });

/** Photos were added to a page: CustomEvent detail, the page now, with appended_on (the
 * revision its text was when their embeds went onto it). */
export const ADDED = "scrap:added";

/** Post a queued capture: JSON, or multipart with its files. Rejects if offline or stalled.
 *
 * XMLHttpRequest, not fetch, because only it reports upload progress: a slow upload that keeps
 * moving may take as long as it needs, but one with no progress for a minute is given up, so it
 * cannot hold the queue (and its lock in every tab) for ever. Progress counts bytes handed to
 * the phone's network stack, which may still hold a few MB when the upload "ends", so the answer
 * then gets a generous wait: at least 2 minutes, or the body at 5 KB/s. 15 minutes is the ceiling.
 */
export function send(
  item: Item,
  Xhr: typeof XMLHttpRequest = XMLHttpRequest,
  stallMs = 60_000,
): Promise<{ status: number; detail?: string }> {
  const { id, text, url, kind, hint, source, created_at, tags, due, priority, files } = item;
  const { page, place } = item; // photos for a page that exists: its own address
  const fields = page
    ? { id, source, created_at }
    : { id, text, url, kind, hint, source, created_at, tags, due, priority, place };
  let body: string | FormData = JSON.stringify(fields);
  if (files.length || page) {
    body = new FormData(); // its text fields go as CRLF; the server makes them LF
    // a field per tag
    for (const [k, v] of Object.entries(fields))
      for (const x of [v].flat()) if (x) body.append(k, x);
    for (const f of files) body.append("file", f.blob, f.name);
  }
  return new Promise((ok, fail) => {
    const xhr = new Xhr();
    let stall: ReturnType<typeof setTimeout> | undefined;
    const wait = (ms: number) => {
      clearTimeout(stall);
      stall = setTimeout(() => xhr.abort(), ms);
    };
    const moving = () => wait(stallMs);
    const size = files.reduce((n, f) => n + f.blob.size, 0);
    const sent = () => wait(Math.max(120_000, (size / 5120) * 1000));
    const timedOut = () => {
      clearTimeout(stall);
      fail(new DOMException("no upload progress", "TimeoutError"));
    };
    xhr.open("POST", page ? `/api/pages/${encodeURIComponent(page)}/captures` : "/api/captures");
    xhr.timeout = 15 * 60_000;
    xhr.upload.onprogress = moving;
    xhr.upload.onload = sent;
    xhr.onabort = xhr.ontimeout = timedOut;
    xhr.onerror = () => {
      clearTimeout(stall);
      fail(new TypeError("network error"));
    };
    xhr.onload = () => {
      clearTimeout(stall);
      let reply: { detail?: string } | undefined;
      try {
        reply = JSON.parse(xhr.responseText);
      } catch {}
      if (xhr.status >= 300) return ok({ status: xhr.status, detail: reply?.detail });
      // Added to a page: the page as it is now, for an editor open on it (pageedit.ts)
      if (page && reply) dispatchEvent(new CustomEvent(ADDED, { detail: reply }));
      ok({ status: xhr.status, detail: undefined });
    };
    if (typeof body === "string") xhr.setRequestHeader("Content-Type", "application/json");
    moving();
    xhr.send(body);
  });
}

export const blobUrl = (sha: string) => `/api/blobs/${sha}`;
/** A JPEG preview of a photo (HEIC too), upright: 480 px for lists, 2048 to view. */
export const previewUrl = (sha: string, size: 480 | 2048) =>
  `/api/blobs/${sha}/preview?size=${size}`;

/** This device's storage, which never throws: with no value, read key; with one, set it
 * (null removes it). null on any error: a private tab or blocked storage keeps nothing, and the
 * app works without it. Every use of localStorage goes through here. */
export function kept(key: string, value?: string | null): string | null {
  try {
    if (value === undefined) return localStorage.getItem(key);
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {}
  return null;
}

const LIMIT = "scrap.max_upload_bytes";

/** The server's upload limit as last seen (0 if never), so the check works offline. */
export const uploadLimit = () => Number(kept(LIMIT)) || 0;

/** Whether bytes of files are too many to send in one request: over the limit, less room
 * for the form's other fields. False if the limit was never seen. */
export function overLimit(bytes: number) {
  const max = uploadLimit();
  return max > 0 && bytes > max - 64 * 1024;
}

export async function learnLimit() {
  try {
    const { max_upload_bytes } = await (await fetch("/healthz")).json();
    if (max_upload_bytes) kept(LIMIT, String(max_upload_bytes));
  } catch {} // offline: keep the last one
}

/** The stall limit, which tests may shorten (localStorage scrap.stall_ms, 1 s to 10 min). */
export function stallLimit(raw: string | null): number {
  const ms = Number(raw);
  return raw && Number.isFinite(ms) && ms >= 1000 && ms <= 600_000 ? ms : 60_000;
}

/** The file to share for a photo: its address, name and type. The original if other apps
 * can read it and it is not huge, else (HEIC, say) the 2048 px JPEG preview; an SVG is its
 * own preview, and Share draws it as a PNG (sharing.ts, svgpng.ts). The name
 * always ends in its type's extension: Android refuses files it can't tell the type of. */
export function shareable(f: FileRef): [string, string, string] {
  const original = /^image\/(jpeg|png|gif|webp)$/.test(f.mime) && f.size <= 20 * 2 ** 20;
  const type = original ? f.mime : f.mime === "image/svg+xml" ? "image/png" : "image/jpeg";
  const ext = type === "image/jpeg" ? "jpg" : type.split("/")[1];
  let name = f.filename || f.sha256.slice(0, 12);
  if (!original) name = name.replace(/\.[^.]*$/, ""); // IMG_1.HEIC is shared as IMG_1.jpg
  if (!new RegExp(`\\.(${ext}${ext === "jpg" ? "|jpeg" : ""})$`, "i").test(name))
    name = `${name}.${ext}`;
  return [original ? blobUrl(f.sha256) : previewUrl(f.sha256, 2048), name, type];
}
