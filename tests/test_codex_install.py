"""Check the generated skill set in a throwaway home."""

import os
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_install(tmp_path):
    def install():
        return subprocess.run(
            [sys.executable, str(ROOT / "codex/install.py"), "--skills-only"],
            env={**os.environ, "HOME": str(tmp_path)},
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )

    assert install().returncode == install().returncode == 0
    root = tmp_path / ".agents/skills"
    expected = {p.stem for p in (ROOT / "commands").glob("sc*.md")}
    assert {p.name for p in root.iterdir()} == expected | {"scrap-memory", "sc-catchup"}
    for skill in root.iterdir():
        _, metadata, body = (skill / "SKILL.md").read_text().split("---\n", 2)
        info = yaml.safe_load(metadata)
        assert info["name"] == skill.name and info["description"]
        assert "/sc" not in body and "ListAgents" not in body
        policy = skill / "agents/openai.yaml"
        if skill.name == "scrap-memory":
            assert not policy.exists()
        else:
            assert not yaml.safe_load(policy.read_text())["policy"][
                "allow_implicit_invocation"
            ]
    existing = root / "sc/SKILL.md"
    existing.write_text("unrelated")
    assert install().returncode != 0
    assert existing.read_text() == "unrelated"


def test_mcp_registration(tmp_path):
    # Simulate the CLI without needing a developer's Codex installation or profile.
    binary = tmp_path / "codex"
    binary.write_text("""#!/bin/sh
set -eu
case "$*" in
  "mcp list --json")
    if test -e registered; then
      echo '[{"name":"scrap","transport":{"url":"https://notes.example/mcp"}}]'
    else
      echo '[]'
    fi ;;
  "mcp add scrap --url https://notes.example/mcp")
    test ! -e registered && touch registered ;;
  *) exit 2 ;;
esac
""")
    binary.chmod(0o700)

    def run(*args):
        return subprocess.run(
            [sys.executable, str(ROOT / "codex/install.py"), *args],
            env={
                **os.environ,
                "HOME": str(tmp_path),
                "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            },
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )

    assert run("--url", "https://notes.example/mcp").returncode == 0
    assert (tmp_path / "registered").exists()
    assert run().returncode == 0
    assert run("--url", "https://other.example/mcp").returncode != 0
