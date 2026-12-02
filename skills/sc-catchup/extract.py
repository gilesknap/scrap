#!/usr/bin/env python3
"""Strip Claude Code transcripts down to their dialogue, one file per local day.

Used by the sc-catchup skill. Reads <root>/*/*.jsonl for each root (default
~/.claude/projects; subagent transcripts, in <session>/subagents/, are not read),
keeps the user and assistant text of messages after --since, and writes to --out:

- <day>.md: the messages of that day's substantial sessions, in time order, each under
  "### HH:MM <project folder> <session id, 8 chars> USER|ASSISTANT"
- minor.md: the same for the minor sessions (fewer than --min-messages messages, or
  under --min-bytes of text, in this run), pooled over every day
- <day>.coverage.md and minor.coverage.md: the "## Coverage" footer for that page (see
  extract())
- index.json: per day, per session and for minor.md, the counts, bytes and times

Tool calls and results, system reminders, task notifications and expanded skills are
left out; a subagent's hand-back keeps its first HANDBACK_CHARS characters, and any one
message is cut at MESSAGE_CHARS. Only Python 3.11's standard library is used.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta, tzinfo
from pathlib import Path
from typing import Any

MESSAGE_CHARS = 6000
HANDBACK_CHARS = 1500
HANDBACK = "[Subagent hand-back]"
# The harness frame around a real hand-back (a skill quoting the marker has none)
HANDBACK_FRAME = re.compile(
    r"<(agent-message|task-notification)\b[^>]*>[\s\S]{0,800}?\[Subagent hand-back\]"
)
PASTED = re.compile(r"<pasted_content\b[^>]*>.*?</pasted_content\b[^>]*>", re.S)
REPORT_FOLLOWS = "The report follows:"
MAX_TAG = 64


@dataclass
class Message:
    ts: datetime
    project: str
    session: str
    role: str  # USER or ASSISTANT
    text: str


@dataclass
class Session:
    id: str
    project: str
    cwd: str = ""
    messages: list[Message] = field(default_factory=list)

    @property
    def bytes(self) -> int:
        return sum(len(m.text.encode()) for m in self.messages)


def parse_time(value: str, tz: tzinfo | None = None) -> datetime:
    """An ISO timestamp, or a date (midnight local time), as an aware datetime."""
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        t = t.replace(tzinfo=tz) if tz else t.astimezone()
    return t


def iso(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _command(text: str) -> str | None:
    """'/name args' for a slash-command echo, which Claude Code stores as tags."""
    name = re.search(r"<command-name>(.*?)</command-name>", text, re.S)
    if not name:
        return None
    args = re.search(r"<command-args>(.*?)</command-args>", text, re.S)
    return f"{name.group(1).strip()} {args.group(1).strip() if args else ''}".strip()


def message_text(entry: dict[str, Any]) -> tuple[str, str] | None:
    """(USER or ASSISTANT, text) of a transcript entry's prose, or None to skip it."""
    kind = entry.get("type")
    if kind not in ("user", "assistant"):
        return None
    if entry.get("isSidechain") or entry.get("isCompactSummary"):
        return None
    msg = entry.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        text = "\n".join(
            b["text"]
            for b in content
            if isinstance(b, dict)
            and b.get("type") == "text"
            and isinstance(b.get("text"), str)
        )
    else:
        return None
    text = text.strip()
    if not text:
        return None
    if kind == "user":
        if HANDBACK_FRAME.search(text):
            report = (
                text.split(REPORT_FOLLOWS, 1)[-1] if REPORT_FOLLOWS in text else text
            )
            report = re.sub(r"</?(agent-message|task-notification)[^>]*>", "", report)
            report = "\n".join(line.strip() for line in report.strip().splitlines())
            if len(report) > HANDBACK_CHARS:
                report = report[:HANDBACK_CHARS] + " …[cut]"
            return "USER", f"{HANDBACK} {report}"
        if entry.get("isMeta"):  # expanded skills and commands, peer notices
            return None
        text = PASTED.sub("[pasted]", text).strip()
        if text.startswith("<"):
            command = _command(text)
            return ("USER", command) if command else None
    if len(text) > MESSAGE_CHARS:
        text = text[:MESSAGE_CHARS] + " …[cut]"
    return ("USER" if kind == "user" else "ASSISTANT"), text


def read_sessions(
    roots: list[Path],
    since: datetime,
    covered: dict[str, datetime] | None = None,
    until: datetime | None = None,
) -> dict[str, Session]:
    """The sessions with messages after since (and after covered[session], if set),
    up to until if given."""
    covered = covered or {}
    sessions: dict[str, Session] = {}
    for root in roots:
        for path in sorted(root.glob("*/*.jsonl")):
            sid, project = path.stem, path.parent.name
            after = max(since, covered.get(sid, since))
            session = Session(sid, project)
            with path.open(errors="replace") as f:
                for line in f:
                    try:
                        entry = json.loads(line)
                        ts = parse_time(entry["timestamp"])
                    except (ValueError, KeyError, TypeError):
                        continue
                    if (
                        not isinstance(entry, dict)
                        or ts <= after
                        or (until and ts > until)
                    ):
                        continue
                    if not session.cwd and isinstance(entry.get("cwd"), str):
                        session.cwd = entry["cwd"]
                    if m := message_text(entry):
                        session.messages.append(Message(ts, project, sid, *m))
            if session.messages:
                if sid in sessions:  # the same session under two roots
                    sessions[sid].messages += session.messages
                else:
                    sessions[sid] = session
    for s in sessions.values():
        s.messages.sort(key=lambda m: m.ts)
    return sessions


def project_tag(session: Session) -> str:
    """project/<slug>: sc-summarise's rule, from the session's working directory."""
    slug = re.sub(r"[^a-zA-Z0-9]", "-", session.cwd) if session.cwd else session.project
    return "project/" + slug[-(MAX_TAG - len("project/")) :]


def is_personal(cwd: str) -> bool:
    """True when the working directory's CLAUDE.md mentions personal-data."""
    try:
        text = (Path(cwd) / "CLAUDE.md").read_text(errors="replace")
    except OSError:
        return False
    return "personal-data" in text.lower()


def render(messages: list[Message], tz: tzinfo | None) -> str:
    return "".join(
        f"\n### {m.ts.astimezone(tz):%H:%M} {m.project} {m.session[:8]} {m.role}\n"
        f"{m.text}\n"
        for m in sorted(messages, key=lambda m: m.ts)
    )


def coverage(
    start: datetime,
    end: datetime,
    messages: list[Message],
    roots: list[Path],
    scope: str = "all",
) -> str:
    """The page's machine-read footer: its range, and each session's last message."""
    last: dict[str, datetime] = {}
    for m in messages:
        last[m.session] = max(last.get(m.session, m.ts), m.ts)
    lines = ["## Coverage", "", f"- from: {iso(start)}", f"- to: {iso(end)}"]
    lines.append(f"- scope: {scope}")
    lines.append("- roots: " + ", ".join(str(r) for r in roots))
    lines += [f"- session {sid}: last {iso(t)}" for sid, t in sorted(last.items())]
    return "\n".join(lines) + "\n"


def summary(messages: list[Message]) -> dict[str, Any]:
    return {
        "messages": len(messages),
        "bytes": sum(len(m.text.encode()) for m in messages),
        "first": iso(min(m.ts for m in messages)),
        "last": iso(max(m.ts for m in messages)),
        "sessions": sorted({m.session for m in messages}),
    }


def extract(
    roots: list[Path],
    out: Path,
    since: datetime,
    until: datetime | None = None,
    covered: dict[str, datetime] | None = None,
    min_messages: int = 20,
    min_bytes: int = 30_000,
    tz: tzinfo | None = None,
    cover_from: datetime | None = None,
) -> dict[str, Any]:
    """Write the day files, minor.md, the coverage footers and index.json to out.

    The day pages' footers tile cover_from (default since) to until with no gap: each
    runs from the end of the one before (so across days with no page) to the end of
    its day, the last to until. The minor page lists its sessions instead, unless it is
    the only page.
    """
    # One root under two names (a symlinked ~/.claude) would read every session twice
    unique: dict[Path, Path] = {}
    for r in roots:
        unique.setdefault(r.resolve(), r)
    roots = list(unique.values())
    now = datetime.now(UTC)
    until = min(until or now, now)  # a future until would claim sessions not yet had
    start = cover_from or since
    sessions = read_sessions(roots, since, covered, until)
    out.mkdir(parents=True, exist_ok=True)
    days: dict[str, list[Message]] = defaultdict(list)
    minor: list[Message] = []
    index: dict[str, Any] = {
        "since": iso(since),
        "until": iso(until),
        "days": {},
        "sessions": {},
    }
    for s in sessions.values():
        small = len(s.messages) < min_messages or s.bytes < min_bytes
        for m in s.messages:
            (minor if small else days[f"{m.ts.astimezone(tz):%Y-%m-%d}"]).append(m)
        index["sessions"][s.id] = {
            "project": s.project,
            "cwd": s.cwd,
            "project_tag": project_tag(s),
            "personal": is_personal(s.cwd) if s.cwd else False,
            "minor": small,
            "days": sorted({f"{m.ts.astimezone(tz):%Y-%m-%d}" for m in s.messages}),
        } | summary(s.messages)
    for i, (day, messages) in enumerate(sorted(days.items())):
        end = datetime.combine(datetime.fromisoformat(day), time(), tz)
        if tz is None:
            end = end.astimezone()
        end = until if i == len(days) - 1 else end + timedelta(days=1)
        (out / f"{day}.md").write_text(render(messages, tz))
        (out / f"{day}.coverage.md").write_text(coverage(start, end, messages, roots))
        start = end
        by_bytes: dict[str, int] = defaultdict(int)
        for m in messages:
            by_bytes[index["sessions"][m.session]["project_tag"]] += len(
                m.text.encode()
            )
        index["days"][day] = {
            "file": f"{day}.md",
            "project_tag": max(by_bytes, key=lambda k: by_bytes[k]),
        } | summary(messages)
    if minor:
        (out / "minor.md").write_text(render(minor, tz))
        (out / "minor.coverage.md").write_text(
            coverage(
                cover_from or since,
                until,
                minor,
                roots,
                "listed" if days else "all",
            )
        )
        index["minor"] = {"file": "minor.md"} | summary(minor)
    (out / "index.json").write_text(json.dumps(index, indent=1) + "\n")
    return index


def _covered(value: str) -> tuple[str, datetime]:
    sid, _, ts = value.partition("=")
    return sid, parse_time(ts)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Transcripts to day files.")
    p.add_argument(
        "--since",
        required=True,
        help="keep messages after this ISO time or date (a date is local midnight)",
    )
    p.add_argument(
        "--roots",
        nargs="+",
        type=Path,
        default=[Path.home() / ".claude" / "projects"],
        help="folders of project transcript folders (default ~/.claude/projects)",
    )
    p.add_argument("--out", type=Path, required=True, help="folder to write to")
    p.add_argument(
        "--covered",
        action="append",
        default=[],
        type=_covered,
        metavar="SESSION=TIME",
        help="a session already summarised up to TIME (repeatable)",
    )
    p.add_argument(
        "--cover-from",
        help="where the first footer starts, if before --since (the days skipped "
        "by capping the range)",
    )
    p.add_argument(
        "--until",
        help="leave out messages after this ISO time or date (to fill a gap); "
        "default now",
    )
    p.add_argument("--min-messages", type=int, default=20)
    p.add_argument("--min-bytes", type=int, default=30_000)
    args = p.parse_args(argv)
    index = extract(
        [r.expanduser() for r in args.roots],
        args.out,
        parse_time(args.since),
        covered=dict(args.covered),
        min_messages=args.min_messages,
        min_bytes=args.min_bytes,
        until=parse_time(args.until) if args.until else None,
        cover_from=parse_time(args.cover_from) if args.cover_from else None,
    )
    for day, d in index["days"].items():
        print(
            f"{day}: {len(d['sessions'])} sessions, {d['messages']} messages, "
            f"{d['bytes'] // 1000} kB, {d['project_tag']}"
        )
    if m := index.get("minor"):
        print(
            f"minor: {len(m['sessions'])} sessions, {m['messages']} messages, "
            f"{m['bytes'] // 1000} kB"
        )
    if not index["days"] and "minor" not in index:
        print(f"Nothing after {index['since']}.")
    print(f"Index: {args.out / 'index.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
