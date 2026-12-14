"""Prove the seats start clean: no global instructions, hooks, memory or skills leak in.

The event counts a seat's standing instructions from outside the room as part of its
mandate, and memory carried over from practice as human input. So the seats run with
their own Claude Code and Codex configuration folders, set in the Band daemon's
environment, and work in a folder with no instruction file above it. This module checks
all three; it reads, and changes nothing.
"""

from __future__ import annotations

import json
import pathlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass

CLAUDE_VARIABLE = "CLAUDE_CONFIG_DIR"
CODEX_VARIABLE = "CODEX_HOME"
# Files that inject instructions when found in a working folder or one above it.
ANCESTOR_INSTRUCTIONS = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "AGENTS.override.md")
# Folders in a Claude configuration folder that inject behaviour when not empty.
CLAUDE_INJECTING_DIRS = ("skills", "agents", "commands", "output-styles", "plugins")
CODEX_INSTRUCTIONS = ("AGENTS.md", "AGENTS.override.md")
CODEX_INJECTING_DIRS = ("prompts", "skills")
# Vendor defaults every fresh install gets; anything else in these folders is a leak.
# Band's own runtime plugin, which Band installs into the seat home it launches.
BAND_PLUGIN = "band-peer@jam"
# claude.ai syncs its catalogue skills into any subscription login; only Anthropic's
# own ones are tolerated (seats also run without the Skill tool).
SYNCED_SKILL_SOURCE_PREFIX = "anthropic"
# Codex ships its built-in skills under skills/.system.
CODEX_SYSTEM_SKILLS = ".system"
# A Codex session log names its working folder near the top of the file.
CODEX_HEAD_BYTES = 8_192


@dataclass(frozen=True)
class Finding:
    where: str
    problem: str

    def __str__(self) -> str:
        return f"{self.where}: {self.problem}"


def _non_empty_dir(path: pathlib.Path) -> bool:
    return path.is_dir() and any(path.iterdir())


def _only_band_plugin(plugins: object) -> bool:
    return isinstance(plugins, dict) and set(plugins) <= {BAND_PLUGIN}


def _claude_skills_ok(skills: pathlib.Path) -> bool:
    """Only claude.ai's synced Anthropic catalogue skills, nothing a person wrote."""
    if {p.name for p in skills.iterdir()} != {"synced"}:
        return False
    for manifest in skills.glob("synced/*/manifest.json"):
        try:
            entries = json.loads(manifest.read_text()).get("skills", [])
        except (json.JSONDecodeError, AttributeError):
            return False
        if not all(
            str(e.get("source", "")).startswith(SYNCED_SKILL_SOURCE_PREFIX) for e in entries
        ):
            return False
    return True


def _claude_plugins_ok(plugins: pathlib.Path) -> bool:
    """Only Band's own runtime plugin is installed."""
    installed = plugins / "installed_plugins.json"
    if not installed.is_file():
        return not any(plugins.glob("cache/*/*"))
    try:
        data = json.loads(installed.read_text())
    except json.JSONDecodeError:
        return False
    return isinstance(data, dict) and _only_band_plugin(data.get("plugins", {}))


def _codex_skills_ok(skills: pathlib.Path) -> bool:
    return {p.name for p in skills.iterdir()} <= {CODEX_SYSTEM_SKILLS}


def _never(_path: pathlib.Path) -> bool:
    return False


CLAUDE_DIR_ALLOWED: dict[str, Callable[[pathlib.Path], bool]] = {
    "skills": _claude_skills_ok,
    "plugins": _claude_plugins_ok,
}
CODEX_DIR_ALLOWED: dict[str, Callable[[pathlib.Path], bool]] = {"skills": _codex_skills_ok}


def _settings_findings(settings: pathlib.Path) -> list[Finding]:
    if not settings.is_file():
        return []
    try:
        data = json.loads(settings.read_text())
    except json.JSONDecodeError:
        return [Finding(str(settings), "is not valid JSON; Claude Code would ignore or fail on it")]
    if not isinstance(data, dict):
        return [Finding(str(settings), "is not a JSON object")]
    findings = []
    for key in ("hooks", "enabledPlugins", "mcpServers"):
        if key == "enabledPlugins" and _only_band_plugin(data.get(key) or {}):
            continue
        if data.get(key):
            findings.append(Finding(str(settings), f"sets `{key}`; a seat must start without them"))
    return findings


def check_claude_home(home: pathlib.Path) -> list[Finding]:
    """A Claude Code configuration folder fit for a seat."""
    if not home.is_dir():
        return [Finding(str(home), "does not exist; run scripts/seat-homes.sh first")]
    findings = []
    if (home / "CLAUDE.md").exists():
        findings.append(
            Finding(str(home / "CLAUDE.md"), "global instructions would reach every seat")
        )
    findings += [
        Finding(str(home / name), "is not empty; it would load into every seat")
        for name in CLAUDE_INJECTING_DIRS
        if _non_empty_dir(home / name) and not CLAUDE_DIR_ALLOWED.get(name, _never)(home / name)
    ]
    for name in ("settings.json", "settings.local.json"):
        findings += _settings_findings(home / name)
    projects = home / "projects"
    if projects.is_dir():
        findings += [
            Finding(str(memory), "holds saved memory from an earlier run; empty it")
            for memory in sorted(projects.glob("*/memory"))
            if _non_empty_dir(memory)
        ]
    return findings


def check_codex_home(home: pathlib.Path) -> list[Finding]:
    """A Codex home folder fit for a seat."""
    if not home.is_dir():
        return [Finding(str(home), "does not exist; run scripts/seat-homes.sh first")]
    findings = [
        Finding(str(home / name), "global instructions would reach every Codex seat")
        for name in CODEX_INSTRUCTIONS
        if (home / name).exists()
    ]
    findings += [
        Finding(str(home / name), "is not empty; it would load into every Codex seat")
        for name in CODEX_INJECTING_DIRS
        if _non_empty_dir(home / name) and not CODEX_DIR_ALLOWED.get(name, _never)(home / name)
    ]
    memories = home / "memories"
    if _non_empty_dir(memories):
        findings.append(Finding(str(memories), "holds saved memory from an earlier run; empty it"))
    return findings


def check_workspace(workspace: pathlib.Path) -> list[Finding]:
    """No instruction file in the workspace or any folder above it."""
    if not workspace.is_dir():
        return [Finding(str(workspace), "does not exist")]
    resolved = workspace.resolve()
    findings = []
    for folder in (resolved, *resolved.parents):
        findings += [
            Finding(str(folder / name), "would be read as standing instructions by a seat")
            for name in ANCESTOR_INSTRUCTIONS
            if (folder / name).is_file()
        ]
    if (resolved / ".claude").is_dir():
        findings.append(
            Finding(str(resolved / ".claude"), "project settings would load into every seat")
        )
    return findings


def claude_project_name(workspace: pathlib.Path) -> str:
    """The folder name Claude Code gives a working folder under `projects/`."""
    return "".join(c if c.isalnum() else "-" for c in str(workspace.resolve()))


def _claude_sessions(home: pathlib.Path, workspace: pathlib.Path) -> list[pathlib.Path]:
    projects = home / "projects"
    if not projects.is_dir():
        return []
    prefix = claude_project_name(workspace)
    return sorted(
        log
        for folder in projects.iterdir()
        if folder.is_dir() and folder.name.startswith(prefix)
        for log in folder.glob("*.jsonl")
    )


def _codex_logs(home: pathlib.Path) -> Iterator[pathlib.Path]:
    sessions = home / "sessions"
    if sessions.is_dir():
        yield from sorted(sessions.rglob("*.jsonl"))


def _codex_sessions(home: pathlib.Path, workspace: pathlib.Path) -> list[pathlib.Path]:
    needle = str(workspace.resolve()).encode()
    found = []
    for log in _codex_logs(home):
        with log.open("rb") as handle:
            if needle in handle.read(CODEX_HEAD_BYTES):
                found.append(log)
    return found


def check_sessions(
    workspace: pathlib.Path,
    seat_claude: pathlib.Path,
    seat_codex: pathlib.Path,
    own_claude: pathlib.Path,
    own_codex: pathlib.Path,
) -> list[Finding]:
    """After seats have worked in `workspace`: their sessions are in the seat homes, and
    none is in your own. A session in your own home means that seat ran with your setup.

    This is proof from files rather than from the daemon's environment, which macOS does
    not show to other processes.
    """
    findings = []
    for kind, seat, own, sessions in (
        ("Claude Code", seat_claude, own_claude, _claude_sessions),
        ("Codex", seat_codex, own_codex, _codex_sessions),
    ):
        if not sessions(seat, workspace):
            findings.append(
                Finding(str(seat), f"holds no {kind} session for {workspace}; no seat used it")
            )
        leaked = sessions(own, workspace)
        if leaked:
            findings.append(
                Finding(
                    str(own),
                    f"holds {len(leaked)} {kind} session(s) for {workspace}: a seat ran with "
                    f"your own setup ({leaked[0].name}). Fix the launch, then start a fresh run",
                )
            )
    return findings


def check_homes(
    claude_home: pathlib.Path, codex_home: pathlib.Path, workspace: pathlib.Path
) -> list[Finding]:
    """Before a run: both seat homes are clean and nothing above the workspace instructs."""
    return (
        check_claude_home(claude_home) + check_codex_home(codex_home) + check_workspace(workspace)
    )
