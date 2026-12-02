"""skills/sc-catchup/extract.py: transcripts to stripped day files and an index."""

import importlib.util
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "sc-catchup" / "extract.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sc_catchup_extract", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclasses look the module up
    spec.loader.exec_module(mod)
    return mod


ex = _load()

SID_A = "aaaaaaaa-0000-0000-0000-000000000001"
SID_B = "bbbbbbbb-0000-0000-0000-000000000002"
HANDBACK_FRAME = (
    'Another Claude session sent a message:\n<agent-message from="a1">\n'
    "[Subagent hand-back] The text below is the final report of a subagent. "
    "The report follows:\n  ## Result\n  Committed abc123.\n</agent-message>"
)


def entry(kind: str, ts: str, content: object, **extra: object) -> dict:
    return {
        "type": kind,
        "timestamp": ts,
        "cwd": "/work/proj",
        "message": {"content": content},
        **extra,
    }


def write(root: Path, project: str, sid: str, entries: list[dict]) -> None:
    folder = root / project
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{sid}.jsonl").write_text(
        "\n".join(json.dumps(e) for e in entries) + "\nnot json\n"
    )


def t(s: str) -> datetime:
    return datetime.fromisoformat(s)


def run(root: Path, out: Path, since: str = "2026-01-01T00:00:00Z", **kw) -> dict:
    kw.setdefault("min_messages", 1)
    kw.setdefault("min_bytes", 1)
    return ex.extract(
        [root], out, t(since), until=t("2026-01-03T12:00:00Z"), tz=UTC, **kw
    )


def test_keeps_dialogue_and_drops_the_rest(tmp_path):
    root = tmp_path / "projects"
    write(
        root,
        "-work-proj",
        SID_A,
        [
            entry("user", "2026-01-01T09:00:00Z", "first question"),
            entry(
                "assistant",
                "2026-01-01T09:01:00Z",
                [
                    {"type": "text", "text": "an answer"},
                    {"type": "tool_use", "name": "Bash", "input": {}},
                ],
            ),
            entry(
                "user",
                "2026-01-01T09:02:00Z",
                [{"type": "tool_result", "content": "SECRET OUTPUT"}],
            ),
            entry(
                "user", "2026-01-01T09:03:00Z", "<system-reminder>x</system-reminder>"
            ),
            entry(
                "user",
                "2026-01-01T09:04:00Z",
                "Base directory for this skill: /s",
                isMeta=True,
            ),
            entry("assistant", "2026-01-01T09:05:00Z", "side", isSidechain=True),
            entry(
                "user",
                "2026-01-01T09:06:00Z",
                "<command-name>/sc-find</command-name>\n"
                "<command-args>ibek</command-args>",
            ),
            {"type": "queue-operation", "timestamp": "2026-01-01T09:07:00Z"},
        ],
    )
    # A subagent transcript is never read
    sub = root / "-work-proj" / SID_A / "subagents"
    sub.mkdir(parents=True)
    (sub / "agent-1.jsonl").write_text(
        json.dumps(entry("user", "2026-01-01T09:08:00Z", "SUBAGENT TEXT"))
    )
    out = tmp_path / "out"
    index = run(root, out)
    text = (out / "2026-01-01.md").read_text()
    assert "### 09:00 -work-proj aaaaaaaa USER\nfirst question\n" in text
    assert "### 09:01 -work-proj aaaaaaaa ASSISTANT\nan answer\n" in text
    assert "### 09:06 -work-proj aaaaaaaa USER\n/sc-find ibek\n" in text
    for gone in ("SECRET", "system-reminder", "Base directory", "side", "SUBAGENT"):
        assert gone not in text
    day = index["days"]["2026-01-01"]
    assert day["messages"] == 3
    assert day["sessions"] == [SID_A]
    assert day["project_tag"] == "project/-work-proj"
    assert (day["first"], day["last"]) == (
        "2026-01-01T09:00:00Z",
        "2026-01-01T09:06:00Z",
    )
    assert json.loads((out / "index.json").read_text()) == index


def test_handback_keeps_the_report_cut_short():
    long = HANDBACK_FRAME.replace("Committed abc123.", "y" * 5000)
    role, text = ex.message_text(
        entry("user", "2026-01-01T09:00:00Z", long, isMeta=True)
    )
    assert role == "USER"
    assert text.startswith("[Subagent hand-back] ## Result\nyyy")
    assert "final report" not in text and "agent-message" not in text
    assert text.endswith(" …[cut]")
    assert len(text) < ex.HANDBACK_CHARS + 50
    _, short = ex.message_text(entry("user", "t", HANDBACK_FRAME, isMeta=True))
    assert short == "[Subagent hand-back] ## Result\nCommitted abc123."


def test_a_skill_quoting_the_marker_is_not_a_handback():
    skill = (
        "Base directory for this skill: /s\nUSER lines starting [Subagent hand-back]"
    )
    assert ex.message_text(entry("user", "t", skill, isMeta=True)) is None
    plain = "what does [Subagent hand-back] mean?"
    assert ex.message_text(entry("user", "t", plain)) == ("USER", plain)


def test_a_handback_after_a_short_preamble_is_kept():
    framed = HANDBACK_FRAME.replace(
        '<agent-message from="a1">\n',
        '<agent-message from="a1">\n<artifact-content-authored-by-others/>\n'
        "Note: the report below quotes a page.\n",
    )
    assert ex.message_text(entry("user", "t", framed, isMeta=True)) == (
        "USER",
        "[Subagent hand-back] ## Result\nCommitted abc123.",
    )


def test_pasted_content_is_dropped_and_the_typed_words_kept():
    text = (
        '<pasted_content id="1fb3">\nlong log\n</pasted_content id="1fb3">\n'
        "why does this fail?"
    )
    assert ex.message_text(entry("user", "t", text)) == (
        "USER",
        "[pasted]\nwhy does this fail?",
    )


def test_long_messages_are_cut():
    _, text = ex.message_text(entry("assistant", "t", "z" * 10_000))
    assert text == "z" * ex.MESSAGE_CHARS + " …[cut]"


def test_since_and_covered_filter(tmp_path):
    root = tmp_path / "projects"
    write(
        root,
        "-work-proj",
        SID_A,
        [
            entry("user", "2026-01-01T09:00:00Z", "old"),
            entry("user", "2026-01-02T09:00:00Z", "a-summarised"),
            entry("user", "2026-01-02T11:00:00Z", "a-new"),
        ],
    )
    write(root, "-work-other", SID_B, [entry("user", "2026-01-02T10:00:00Z", "b-new")])
    out = tmp_path / "out"
    index = run(
        root,
        out,
        since="2026-01-01T12:00:00Z",
        covered={SID_A: t("2026-01-02T09:00:00Z")},
    )
    text = (out / "2026-01-02.md").read_text()
    assert "a-new" in text and "b-new" in text
    assert "old" not in text and "a-summarised" not in text
    assert list(index["days"]) == ["2026-01-02"]
    # Messages in time order across sessions
    assert text.index("b-new") < text.index("a-new")


def test_a_root_under_two_names_is_read_once(tmp_path):
    root = tmp_path / "projects"
    write(root, "-work-proj", SID_A, [entry("user", "2026-01-02T09:00:00Z", "hello")])
    alias = tmp_path / "alias"
    alias.symlink_to(root)
    out = tmp_path / "out"
    index = ex.extract(
        [root, alias],
        out,
        t("2026-01-01T00:00:00Z"),
        until=t("2026-01-03T12:00:00Z"),
        tz=UTC,
        min_messages=1,
        min_bytes=1,
    )
    assert index["sessions"][SID_A]["messages"] == 1
    assert f"- roots: {root}\n" in (out / "2026-01-02.coverage.md").read_text()


def test_days_coverage_and_minor_sessions(tmp_path):
    root = tmp_path / "projects"
    big = [
        entry("user", f"2026-01-0{d}T0{h}:00:00Z", f"day {d} msg {h} " + "x" * 100)
        for d in (1, 2)
        for h in range(5)
    ]
    write(root, "-work-proj", SID_A, big)
    write(
        root,
        "-home-me",
        SID_B,
        [entry("user", "2026-01-02T10:00:00Z", "tiny", cwd="/home/me")],
    )
    out = tmp_path / "out"
    index = run(root, out, since="2026-01-01T03:00:00Z", min_messages=3, min_bytes=200)
    assert list(index["days"]) == ["2026-01-01", "2026-01-02"]
    assert index["minor"]["sessions"] == [SID_B]
    assert "tiny" in (out / "minor.md").read_text()
    assert "tiny" not in (out / "2026-01-02.md").read_text()
    assert index["sessions"][SID_B]["minor"] is True
    assert index["sessions"][SID_B]["project_tag"] == "project/-home-me"
    assert index["sessions"][SID_A]["days"] == ["2026-01-01", "2026-01-02"]
    assert (out / "2026-01-01.coverage.md").read_text() == (
        "## Coverage\n\n- from: 2026-01-01T03:00:00Z\n- to: 2026-01-02T00:00:00Z\n"
        f"- scope: all\n- roots: {root}\n"
        f"- session {SID_A}: last 2026-01-01T04:00:00Z\n"
    )
    last_day = (out / "2026-01-02.coverage.md").read_text()
    # The last day page runs to the time of the run
    assert "- from: 2026-01-02T00:00:00Z\n- to: 2026-01-03T12:00:00Z\n" in last_day
    minor = (out / "minor.coverage.md").read_text()
    assert "- from: 2026-01-01T03:00:00Z\n- to: 2026-01-03T12:00:00Z\n" in minor
    assert "- scope: listed\n" in minor
    assert f"- session {SID_B}: last 2026-01-02T10:00:00Z" in minor


def test_day_footers_leave_no_gap(tmp_path):
    """Days with no page fall in the next page's range; cover_from starts the first."""
    root = tmp_path / "projects"
    write(
        root,
        "-work-proj",
        SID_A,
        [
            entry("user", "2026-01-01T10:00:00Z", "one"),
            entry("user", "2026-01-03T10:00:00Z", "three"),
        ],
    )
    out = tmp_path / "out"
    run(root, out, since="2026-01-01T05:00:00Z", cover_from=t("2025-12-30T00:00:00Z"))
    first = (out / "2026-01-01.coverage.md").read_text()
    third = (out / "2026-01-03.coverage.md").read_text()
    assert "- from: 2025-12-30T00:00:00Z\n- to: 2026-01-02T00:00:00Z\n" in first
    assert "- from: 2026-01-02T00:00:00Z\n- to: 2026-01-03T12:00:00Z\n" in third


def test_a_run_of_only_minor_sessions_covers_its_range(tmp_path):
    root = tmp_path / "projects"
    write(root, "-work-proj", SID_A, [entry("user", "2026-01-02T10:00:00Z", "hi")])
    out = tmp_path / "out"
    index = run(root, out, min_messages=5)
    assert index["days"] == {}
    assert "- scope: all\n" in (out / "minor.coverage.md").read_text()


def test_until_fills_just_a_gap(tmp_path):
    root = tmp_path / "projects"
    write(
        root,
        "-work-proj",
        SID_A,
        [
            entry("user", "2026-01-01T10:00:00Z", "before"),
            entry("user", "2026-01-02T10:00:00Z", "in the gap"),
            entry("user", "2026-01-03T10:00:00Z", "after"),
        ],
    )
    out = tmp_path / "out"
    args = ["--since", "2026-01-02T00:00:00Z", "--until", "2026-01-03T00:00:00Z"]
    assert (
        ex.main(
            [
                *args,
                "--roots",
                str(root),
                "--out",
                str(out),
                "--min-messages",
                "1",
                "--min-bytes",
                "1",
            ]
        )
        == 0
    )
    index = json.loads((out / "index.json").read_text())
    assert list(index["days"]) == ["2026-01-02"]
    assert "in the gap" in (out / "2026-01-02.md").read_text()
    assert (
        "- to: 2026-01-03T00:00:00Z\n" in (out / "2026-01-02.coverage.md").read_text()
    )


def test_a_future_until_is_clamped_to_now(tmp_path):
    root = tmp_path / "projects"
    write(root, "-work-proj", SID_A, [entry("user", "2026-01-02T10:00:00Z", "hi")])
    index = ex.extract(
        [root],
        tmp_path / "out",
        t("2026-01-01T00:00:00Z"),
        until=t("2999-01-01T00:00Z"),
    )
    assert t(index["until"]) <= datetime.now(UTC)


def test_personal_data_flag(tmp_path):
    private = tmp_path / "private"
    private.mkdir()
    (private / "CLAUDE.md").write_text("This folder holds Personal-Data.\n")
    root = tmp_path / "projects"
    write(
        root,
        "p",
        SID_A,
        [entry("user", "2026-01-02T10:00:00Z", "hi", cwd=str(private))],
    )
    index = run(root, tmp_path / "out")
    assert index["sessions"][SID_A]["personal"] is True


def test_main_runs_with_arguments(tmp_path, capsys):
    root = tmp_path / "projects"
    write(root, "-work-proj", SID_A, [entry("user", "2026-01-02T10:00:00Z", "hello")])
    out = tmp_path / "out"
    assert (
        ex.main(
            [
                "--since",
                "2026-01-01",
                "--roots",
                str(root),
                "--out",
                str(out),
                "--covered",
                f"{SID_B}=2026-01-02T00:00:00Z",
            ]
        )
        == 0
    )
    printed = capsys.readouterr().out
    assert "minor: 1 sessions, 1 messages" in printed
    assert (out / "index.json").exists()
