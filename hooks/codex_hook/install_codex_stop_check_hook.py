#!/usr/bin/env python3
"""Install the Codex Stop hook into ~/.codex/hooks.json."""
import argparse
import json
import shlex
from pathlib import Path


HOOK_SCRIPT_NAME = "auto_check_task_complete.py"


def repo_root():
    return Path(__file__).resolve().parents[2]


def hook_script_path():
    return Path(__file__).resolve().parent / HOOK_SCRIPT_NAME


def default_hooks_json_path():
    return Path.home() / ".codex" / "hooks.json"


def read_hooks_config(path):
    if not path.exists():
        return {}

    with open(str(path), "r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, dict):
        raise RuntimeError("hooks config must be a JSON object: {}".format(path))
    return data


def write_hooks_config(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def build_hook_entry(python_bin, timeout):
    script = hook_script_path()
    if not script.exists():
        raise RuntimeError("hook script not found: {}".format(script))

    return {
        "type": "command",
        "command": "CODEX_STOP_CHECK_STATE_DIR={} {} {}".format(
            shlex.quote(str(repo_root())),
            shlex.quote(python_bin),
            shlex.quote(str(script)),
        ),
        "timeout": timeout,
        "statusMessage": "Checking task completion",
    }


def is_managed_hook(hook):
    if not isinstance(hook, dict):
        return False

    command = hook.get("command", "")
    return HOOK_SCRIPT_NAME in command or str(hook_script_path()) in command


def hooks_section(config):
    hooks = config.get("hooks", {})
    if not isinstance(hooks, dict):
        raise RuntimeError("hooks must be a JSON object")

    legacy_stop_groups = config.pop("Stop", None)
    if legacy_stop_groups is not None:
        if not isinstance(legacy_stop_groups, list):
            raise RuntimeError("Stop hooks must be a JSON array")

        existing_stop_groups = hooks.get("Stop", [])
        if not isinstance(existing_stop_groups, list):
            raise RuntimeError("Stop hooks must be a JSON array")

        hooks["Stop"] = legacy_stop_groups + existing_stop_groups

    config["hooks"] = hooks
    return hooks


def merge_stop_hook(config, hook_entry):
    hooks = hooks_section(config)
    stop_groups = hooks.get("Stop", [])
    if not isinstance(stop_groups, list):
        raise RuntimeError("Stop hooks must be a JSON array")

    filtered_groups = []
    for group in stop_groups:
        if not isinstance(group, dict):
            filtered_groups.append(group)
            continue

        old_hooks = group.get("hooks", [])
        if not isinstance(old_hooks, list):
            filtered_groups.append(group)
            continue

        kept_hooks = [hook for hook in old_hooks if not is_managed_hook(hook)]
        if kept_hooks:
            new_group = dict(group)
            new_group["hooks"] = kept_hooks
            filtered_groups.append(new_group)

    filtered_groups.append({"hooks": [hook_entry]})
    hooks["Stop"] = filtered_groups
    return config


def build_parser():
    parser = argparse.ArgumentParser(
        description="Install the repository Codex Stop hook into ~/.codex/hooks.json."
    )
    parser.add_argument(
        "--hooks-json",
        default=str(default_hooks_json_path()),
        help="Path to Codex hooks.json. Defaults to ~/.codex/hooks.json.",
    )
    parser.add_argument(
        "--python",
        default="python3",
        help="Python executable used by Codex to run the hook. Defaults to python3.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=10,
        help="Hook timeout in seconds. Defaults to 10.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the merged hooks config without writing it.",
    )
    return parser


def main():
    args = build_parser().parse_args()
    hooks_json = Path(args.hooks_json).expanduser().resolve()
    config = read_hooks_config(hooks_json)
    hook_entry = build_hook_entry(args.python, args.timeout)
    merged = merge_stop_hook(config, hook_entry)

    if args.dry_run:
        print("[codex-hook-install] dry-run: would update {}".format(hooks_json))
        print(json.dumps(merged, indent=2, ensure_ascii=False))
        return

    write_hooks_config(hooks_json, merged)
    print("[codex-hook-install] updated {}".format(hooks_json))
    print("[codex-hook-install] installed {}".format(hook_script_path()))


if __name__ == "__main__":
    main()
