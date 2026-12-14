import json
import pathlib

from baseline_breaker import isolation


def clean_homes(tmp_path: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path, pathlib.Path]:
    claude, codex, workspace = tmp_path / "claude", tmp_path / "codex", tmp_path / "work" / "result"
    for folder in (claude, codex, workspace):
        folder.mkdir(parents=True)
    (claude / "settings.json").write_text(json.dumps({"permissions": {}}))
    (claude / "skills").mkdir()
    return claude, codex, workspace


def test_clean_homes_pass(tmp_path: pathlib.Path) -> None:
    assert isolation.check_homes(*clean_homes(tmp_path)) == []


def test_global_instructions_hooks_skills_and_memory_are_found(tmp_path: pathlib.Path) -> None:
    claude, codex, workspace = clean_homes(tmp_path)
    (claude / "CLAUDE.md").write_text("always do X")
    (claude / "settings.json").write_text(
        json.dumps({"hooks": {"PreToolUse": []}, "enabledPlugins": {"p": True}})
    )
    (claude / "skills" / "s").mkdir()
    memory = claude / "projects" / "-x" / "memory"
    memory.mkdir(parents=True)
    (memory / "MEMORY.md").write_text("remember")
    (codex / "AGENTS.md").write_text("always do Y")
    (codex / "memories").mkdir()
    (codex / "memories" / "m").write_text("y")
    found = [str(f) for f in isolation.check_homes(claude, codex, workspace)]
    joined = "\n".join(found)
    for expected in (
        "CLAUDE.md",
        "skills",
        "`hooks`",
        "`enabledPlugins`",
        "saved memory",
        "AGENTS.md",
        "memories",
    ):
        assert expected in joined, expected


def test_bad_settings_files(tmp_path: pathlib.Path) -> None:
    claude, codex, workspace = clean_homes(tmp_path)
    (claude / "settings.json").write_text("{nope")
    (claude / "settings.local.json").write_text("[]")
    found = "\n".join(str(f) for f in isolation.check_homes(claude, codex, workspace))
    assert "not valid JSON" in found
    assert "not a JSON object" in found


def test_missing_homes_say_how_to_make_them(tmp_path: pathlib.Path) -> None:
    found = isolation.check_homes(tmp_path / "a", tmp_path / "b", tmp_path / "c")
    assert [f.problem for f in found] == [
        "does not exist; run scripts/seat-homes.sh first",
        "does not exist; run scripts/seat-homes.sh first",
        "does not exist",
    ]


def test_instruction_files_above_the_workspace_are_found(tmp_path: pathlib.Path) -> None:
    _, _, workspace = clean_homes(tmp_path)
    (tmp_path / "work" / "AGENTS.md").write_text("standing orders")
    (workspace / "CLAUDE.md").write_text("more orders")
    (workspace / ".claude").mkdir()
    found = [f.where for f in isolation.check_workspace(workspace)]
    assert str((tmp_path / "work" / "AGENTS.md").resolve()) in found
    assert str((workspace / "CLAUDE.md").resolve()) in found
    assert str((workspace / ".claude").resolve()) in found


def claude_session(home: pathlib.Path, workspace: pathlib.Path) -> None:
    folder = home / "projects" / isolation.claude_project_name(workspace)
    folder.mkdir(parents=True)
    (folder / "s1.jsonl").write_text("{}\n")


def codex_session(home: pathlib.Path, workspace: pathlib.Path) -> None:
    folder = home / "sessions" / "2026" / "12" / "18"
    folder.mkdir(parents=True)
    (folder / "rollout-1.jsonl").write_text(json.dumps({"cwd": str(workspace.resolve())}) + "\n")


def test_sessions_in_seat_homes_only_pass(tmp_path: pathlib.Path) -> None:
    claude, codex, workspace = clean_homes(tmp_path)
    own_claude, own_codex = tmp_path / "own-claude", tmp_path / "own-codex"
    own_claude.mkdir()
    own_codex.mkdir()
    claude_session(claude, workspace)
    codex_session(codex, workspace)
    assert isolation.check_sessions(workspace, claude, codex, own_claude, own_codex) == []


def test_a_session_in_your_own_home_is_a_leak(tmp_path: pathlib.Path) -> None:
    claude, codex, workspace = clean_homes(tmp_path)
    own_claude, own_codex = tmp_path / "own-claude", tmp_path / "own-codex"
    claude_session(own_claude, workspace)
    codex_session(own_codex, workspace)
    found = [
        str(f) for f in isolation.check_sessions(workspace, claude, codex, own_claude, own_codex)
    ]
    assert len(found) == 4
    assert sum("no seat used it" in f for f in found) == 2
    assert sum("ran with your own setup" in f for f in found) == 2


def test_project_name_matches_claude_codes_folder_naming(tmp_path: pathlib.Path) -> None:
    name = isolation.claude_project_name(tmp_path)
    assert name.startswith("-")
    assert "/" not in name


def _vendor_defaults(claude: pathlib.Path, codex: pathlib.Path) -> pathlib.Path:
    """What Band, claude.ai sync and Codex put into a fresh seat home."""
    synced = claude / "skills" / "synced" / "org_user"
    (synced / "pdf").mkdir(parents=True)
    manifest = synced / "manifest.json"
    manifest.write_text(json.dumps({"skills": [{"name": "pdf", "source": "anthropic-example"}]}))
    plugins = claude / "plugins"
    (plugins / "cache" / "jam" / "band-peer" / "0.6.2").mkdir(parents=True)
    (plugins / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {"band-peer@jam": [{"scope": "user"}]}})
    )
    (claude / "settings.json").write_text(json.dumps({"enabledPlugins": {"band-peer@jam": True}}))
    (codex / "skills" / ".system" / "imagegen").mkdir(parents=True)
    return manifest


def test_vendor_defaults_pass(tmp_path: pathlib.Path) -> None:
    claude, codex, workspace = clean_homes(tmp_path)
    _vendor_defaults(claude, codex)
    assert isolation.check_homes(claude, codex, workspace) == []


def test_anything_beyond_vendor_defaults_is_found(tmp_path: pathlib.Path) -> None:
    claude, codex, workspace = clean_homes(tmp_path)
    manifest = _vendor_defaults(claude, codex)
    manifest.write_text(json.dumps({"skills": [{"name": "mine", "source": "user"}]}))
    (claude / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"plugins": {"band-peer@jam": [], "other@market": []}})
    )
    (claude / "settings.json").write_text(
        json.dumps({"enabledPlugins": {"band-peer@jam": True, "other@market": True}})
    )
    (codex / "skills" / "mine").mkdir()
    joined = "\n".join(str(f) for f in isolation.check_homes(claude, codex, workspace))
    assert f"{claude / 'skills'}:" in joined
    assert f"{claude / 'plugins'}:" in joined
    assert "`enabledPlugins`" in joined
    assert f"{codex / 'skills'}:" in joined


def test_a_personal_skill_beside_synced_ones_is_found(tmp_path: pathlib.Path) -> None:
    claude, codex, workspace = clean_homes(tmp_path)
    _vendor_defaults(claude, codex)
    (claude / "skills" / "html-doc").mkdir()
    joined = "\n".join(str(f) for f in isolation.check_homes(claude, codex, workspace))
    assert f"{claude / 'skills'}:" in joined
