#!/usr/bin/env python3
import argparse
import json
import os
import shutil
from pathlib import Path


def default_repo_root():
    return Path(__file__).resolve().parents[3]


def resolve_path(path):
    return Path(path).expanduser().resolve()


def join_repo_path(repo_root, relative_path):
    relative = Path(relative_path)
    if relative.is_absolute():
        raise RuntimeError("refusing absolute path outside repo mapping: {}".format(relative_path))

    full_path = (repo_root / relative).resolve()
    try:
        common = os.path.commonpath([str(repo_root), str(full_path)])
    except ValueError:
        common = ""

    if common != str(repo_root):
        raise RuntimeError(
            "refusing path outside repo root: {} -> {}".format(relative_path, full_path)
        )

    return full_path


def join_home_path(relative_path):
    home = Path.home().resolve()
    target = Path(relative_path)
    if str(target).startswith("~") or target.is_absolute():
        full_path = target.expanduser().resolve()
    else:
        full_path = (home / target).resolve()

    try:
        common = os.path.commonpath([str(home), str(full_path)])
    except ValueError:
        common = ""

    if common != str(home):
        raise RuntimeError("refusing path outside home: {} -> {}".format(relative_path, full_path))

    return full_path


def copy_item(source, target):
    if source.is_symlink():
        os.symlink(os.readlink(str(source)), str(target), target_is_directory=source.is_dir())
    elif source.is_dir():
        shutil.copytree(str(source), str(target), symlinks=True)
    else:
        shutil.copy2(str(source), str(target))


def sync_directory(name, source, target, dry_run):
    if not source.is_dir():
        raise RuntimeError("source directory not found for {}: {}".format(name, source))

    print("[{}]".format(name))
    print("  source: {}".format(source))
    print("  target: {}".format(target))
    print("  action: delete target directory, then copy source contents")

    if dry_run:
        if target.exists() or target.is_symlink():
            print("  dry-run: would remove target directory")
        else:
            print("  dry-run: target directory does not exist")
        print("  dry-run: would create target directory and copy contents")
        return

    target.parent.mkdir(parents=True, exist_ok=True)

    if target.exists() or target.is_symlink():
        if target.is_symlink():
            raise RuntimeError("refusing to remove symlink target directory: {}".format(target))
        if not target.is_dir():
            raise RuntimeError("refusing to remove non-directory target path: {}".format(target))
        shutil.rmtree(str(target))

    target.mkdir(parents=True, exist_ok=True)

    for item in source.iterdir():
        copy_item(item, target / item.name)

    print("  synced")


def collect_hook_scripts(source_dir):
    """Collect all .py files from the hook source directory."""
    scripts = []
    for item in sorted(source_dir.iterdir()):
        if item.is_file() and item.suffix == ".py":
            scripts.append(item)
    return scripts


def sync_hook_scripts(source_dir, target_dir, dry_run):
    """Copy hook scripts from repo to ~/.claude/hooks/, creating the directory if needed."""
    if not source_dir.is_dir():
        raise RuntimeError("hook source directory not found: {}".format(source_dir))

    scripts = collect_hook_scripts(source_dir)
    if not scripts:
        print("[hooks] no .py scripts found in {}".format(source_dir))
        return []

    print("[hooks]")
    print("  source: {}".format(source_dir))
    print("  target: {}".format(target_dir))
    print("  scripts: {}".format(", ".join(s.name for s in scripts)))

    if dry_run:
        if not target_dir.exists():
            print("  dry-run: would create target directory")
        for s in scripts:
            print("  dry-run: would copy {} -> {}".format(s.name, target_dir / s.name))
        return [s.name for s in scripts]

    target_dir.mkdir(parents=True, exist_ok=True)
    for s in scripts:
        shutil.copy2(str(s), str(target_dir / s.name))
        print("  copied: {}".format(s.name))

    print("  synced")
    return [s.name for s in scripts]


def merge_hooks_into_settings(settings_path, script_names, dry_run):
    """Merge hook entries for synced scripts into ~/.claude/settings.json without overwriting other config."""
    if not script_names:
        return

    hook_events = ["Stop", "SubagentStop"]
    new_hooks_by_event = {}
    for event in hook_events:
        hook_entries = []
        for name in script_names:
            hook_entries.append({
                "type": "command",
                "command": "CLAUDE_AUTO_CONTINUE_MAX=10 CLAUDE_AUTO_CONTINUE_MODE=block python3 ~/.claude/hooks/{}".format(name),
                "timeout": 5,
            })
        new_hooks_by_event[event] = hook_entries

    existing = {}
    if settings_path.exists():
        with open(str(settings_path), "r", encoding="utf-8") as f:
            existing = json.load(f)

    hooks_section = existing.get("hooks", {})

    for event, new_entries in new_hooks_by_event.items():
        existing_matchers = hooks_section.get(event, [])
        # Build a set of script names we are about to manage
        managed_scripts = set()
        for entry in new_entries:
            for name in script_names:
                if name in entry["command"]:
                    managed_scripts.add(name)

        # Remove old managed entries by matching script name (not exact command)
        def is_managed(command_str):
            return any(s in command_str for s in managed_scripts)

        filtered_matchers = []
        for matcher_block in existing_matchers:
            old_hooks = matcher_block.get("hooks", [])
            kept_hooks = [h for h in old_hooks if not is_managed(h.get("command", ""))]
            if kept_hooks:
                filtered_block = dict(matcher_block)
                filtered_block["hooks"] = kept_hooks
                filtered_matchers.append(filtered_block)

        # Append the new matcher block
        new_matcher_block = {
            "matcher": "*",
            "hooks": new_entries,
        }
        filtered_matchers.append(new_matcher_block)
        hooks_section[event] = filtered_matchers

    existing["hooks"] = hooks_section

    if dry_run:
        print("[hooks-settings] dry-run: would update {}".format(settings_path))
        print("  hook events: {}".format(", ".join(hook_events)))
        return

    settings_path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(settings_path), "w", encoding="utf-8") as f:
        json.dump(existing, f, indent=2, ensure_ascii=False)
        f.write("\n")

    print("[hooks-settings] updated {}".format(settings_path))
    print("  hook events: {}".format(", ".join(hook_events)))


def build_parser():
    parser = argparse.ArgumentParser(
        description="Sync repository-managed skills, agents, and commands after explicit authorization."
    )
    parser.add_argument("--all", action="store_true", help="Sync all supported scopes.")
    parser.add_argument("--skills", action="store_true", help="Sync skills to ~/.cc-switch/skills.")
    parser.add_argument(
        "--commands",
        action="store_true",
        help="Sync commands to both ~/.codex/commands and ~/.claude/commands.",
    )
    parser.add_argument(
        "--codex-agents",
        action="store_true",
        help="Sync codex-agents/agents to ~/.codex/agents.",
    )
    parser.add_argument(
        "--codex-commands",
        action="store_true",
        help="Sync commands to ~/.codex/commands.",
    )
    parser.add_argument(
        "--claude-agents",
        action="store_true",
        help="Sync cc-agents/agents to ~/.claude/agents.",
    )
    parser.add_argument(
        "--claude-commands",
        action="store_true",
        help="Sync commands to ~/.claude/commands.",
    )
    parser.add_argument(
        "--hooks",
        action="store_true",
        help="Sync hooks/claude_code_hook scripts to ~/.claude/hooks/ and merge into settings.json.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print planned actions only.")
    parser.add_argument(
        "--confirm-explicit-sync",
        action="store_true",
        help="Required for actual sync because target directories are deleted first.",
    )
    parser.add_argument(
        "--repo-root",
        default=str(default_repo_root()),
        help="Repository root. Defaults to the root containing this skill.",
    )
    parser.add_argument(
        "--cc-switch-dir",
        default=".cc-switch",
        help="Target directory name under home for skills. Defaults to .cc-switch.",
    )
    return parser


def main():
    args = build_parser().parse_args()
    repo_root = resolve_path(args.repo_root)
    if not repo_root.is_dir():
        raise RuntimeError("repo root is not a directory: {}".format(repo_root))

    sync_skills = args.skills or args.all
    sync_codex_commands = args.commands or args.codex_commands or args.all
    sync_claude_commands = args.commands or args.claude_commands or args.all
    sync_codex_agents = args.codex_agents or args.all
    sync_claude_agents = args.claude_agents or args.all
    sync_hooks = args.hooks or args.all

    if not (
        sync_skills
        or sync_codex_commands
        or sync_claude_commands
        or sync_codex_agents
        or sync_claude_agents
        or sync_hooks
    ):
        raise RuntimeError(
            "select at least one scope: --skills, --commands, --codex-commands, "
            "--claude-commands, --codex-agents, --claude-agents, --hooks, or --all"
        )

    if not args.dry_run and not args.confirm_explicit_sync:
        raise RuntimeError(
            "actual sync requires --confirm-explicit-sync because target directories are deleted before copying"
        )

    jobs = []
    if sync_skills:
        jobs.append(
            (
                "skills",
                join_repo_path(repo_root, "skills"),
                join_home_path(os.path.join(args.cc_switch_dir, "skills")),
            )
        )
    if sync_codex_agents:
        jobs.append(
            (
                "codex-agents",
                join_repo_path(repo_root, os.path.join("codex-agents", "agents")),
                join_home_path(os.path.join(".codex", "agents")),
            )
        )
    if sync_codex_commands:
        jobs.append(
            (
                "codex-commands",
                join_repo_path(repo_root, "commands"),
                join_home_path(os.path.join(".codex", "commands")),
            )
        )
    if sync_claude_agents:
        jobs.append(
            (
                "cc-agents",
                join_repo_path(repo_root, os.path.join("cc-agents", "agents")),
                join_home_path(os.path.join(".claude", "agents")),
            )
        )
    if sync_claude_commands:
        jobs.append(
            (
                "claude-commands",
                join_repo_path(repo_root, "commands"),
                join_home_path(os.path.join(".claude", "commands")),
            )
        )

    print("repo: {}".format(repo_root))
    print("mode: {}".format("dry-run" if args.dry_run else "actual sync"))
    for name, source, target in jobs:
        sync_directory(name, source, target, args.dry_run)

    # Hooks synchronization (separate from directory syncs)
    if sync_hooks:
        hook_source = join_repo_path(repo_root, os.path.join("hooks", "claude_code_hook"))
        hook_target = join_home_path(os.path.join(".claude", "hooks"))
        settings_path = join_home_path(os.path.join(".claude", "settings.json"))

        script_names = sync_hook_scripts(hook_source, hook_target, args.dry_run)
        merge_hooks_into_settings(settings_path, script_names, args.dry_run)


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        raise SystemExit(str(exc))
