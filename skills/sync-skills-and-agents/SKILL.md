---
name: sync-skills-and-agents
description: 同步本仓库维护的 skills、agents、commands 和 hooks 模板到本地工具目录。仅在用户明确要求同步 skills、agents、commands 或 hooks 时使用；严禁因为创建、修改、分析或检查 skill、agent、command、hook、配置而自主触发同步。
---

# 同步 Skills、Agents、Commands 和 Hooks

## 目的

将本仓库中的可复用配置同步到本地工具目录，并且在同步前删除目标目录中的旧内容，保证目标目录与仓库源目录一致。Hooks 同步会将脚本复制到 `~/.claude/hooks/` 并将配置合并到 `~/.claude/settings.json`，不覆盖已有的其他配置。

## 触发条件

只有用户明确要求同步时才使用本 skill，例如：

- “同步 skills”
- “同步 agents”
- “同步 commands”
- “同步 hooks”
- “把 skills、agents、commands 和 hooks 同步一下”
- “执行本仓库的 skills/agents/commands/hooks 同步”

以下情况严禁触发同步：

- 用户只是要求新增、修改、审查或分析某个 skill、agent、command 或 hook。
- 用户只是提到同步规则，但没有要求现在执行同步。
- 用户要求检查路径、查看差异、解释流程或评估风险。
- agent 认为”顺手同步一下”可能有帮助。

如果用户明确要求同步，但没有明确指定同步范围，则默认同步所有类型：skills、codex agents、claude agents、codex commands、claude commands 和 hooks。

只有在用户是否要”同步”这件事本身不明确时，才先问一个简短确认问题；在用户明确回答前不要执行删除或复制。

## 路径映射

默认同步关系如下：

- `skills` -> `~/.cc-switch/skills`
- `codex-agents/agents` -> `~/.codex/agents`
- `cc-agents/agents` -> `~/.claude/agents`
- `commands` -> `~/.codex/commands`
- `commands` -> `~/.claude/commands`
- `hooks/claude_code_hook/*.py` -> `~/.claude/hooks/`（脚本复制）+ `~/.claude/settings.json`（hook 配置合并）

注意：目标路径均为用户 home 目录下的工具目录，不是仓库内的隐藏目录。

## Hooks 同步细节

Hooks 同步分两步：

1. **脚本复制**：将仓库 `hooks/claude_code_hook/` 下所有 `.py` 文件复制到 `~/.claude/hooks/`。如果目标目录不存在则自动创建。采用增量覆盖方式（不删除目标目录中已有的其他文件）。
2. **配置合并**：将同步的脚本注册到 `~/.claude/settings.json` 的 `hooks` 配置段中，为每个脚本在 `Stop` 和 `SubagentStop` 事件上添加 hook 条目。合并逻辑会：
   - 读取现有 `settings.json`，保留所有非 hooks 配置（env、permissions 等）
   - 仅替换与本脚本管理的 command 相同的旧条目，不影响其他 hook 配置
   - 追加新的 matcher 块

## 执行流程

1. 复述本次用户明确要求同步的范围：skills、agents、commands、hooks 或全部；如果用户没有指定范围，按全部处理。
2. 明确告知同步会先删除对应目标目录，再从仓库源目录复制。Hooks 同步不会删除目标目录，仅覆盖同名文件并合并 settings.json。
3. 对照路径映射确认源目录和目标目录。
4. 先 dry-run，确认将删除和复制的目录符合预期。
5. 只有在用户已明确要求执行同步时，才运行实际同步命令。
6. 同步完成后汇报实际同步的范围和目标路径。

## 命令

从仓库根目录执行脚本。dry-run 不会删除或复制：

```bash
python3 skills/sync-skills-and-agents/scripts/sync_workbench_assets.py --skills --dry-run
python3 skills/sync-skills-and-agents/scripts/sync_workbench_assets.py --commands --dry-run
python3 skills/sync-skills-and-agents/scripts/sync_workbench_assets.py --codex-agents --claude-agents --dry-run
python3 skills/sync-skills-and-agents/scripts/sync_workbench_assets.py --codex-commands --claude-commands --dry-run
python3 skills/sync-skills-and-agents/scripts/sync_workbench_assets.py --hooks --dry-run
python3 skills/sync-skills-and-agents/scripts/sync_workbench_assets.py --all --dry-run
```

实际同步必须带 `--confirm-explicit-sync`：

```bash
python3 skills/sync-skills-and-agents/scripts/sync_workbench_assets.py --skills --confirm-explicit-sync
python3 skills/sync-skills-and-agents/scripts/sync_workbench_assets.py --commands --confirm-explicit-sync
python3 skills/sync-skills-and-agents/scripts/sync_workbench_assets.py --codex-agents --claude-agents --confirm-explicit-sync
python3 skills/sync-skills-and-agents/scripts/sync_workbench_assets.py --codex-commands --claude-commands --confirm-explicit-sync
python3 skills/sync-skills-and-agents/scripts/sync_workbench_assets.py --hooks --confirm-explicit-sync
python3 skills/sync-skills-and-agents/scripts/sync_workbench_assets.py --all --confirm-explicit-sync
```

## 校验清单

- 用户已经明确要求”现在同步”。
- 当前任务不是单纯创建、修改、分析或审查 skill/agent/hook。
- 同步范围已经明确；如果用户未指定范围，已默认选择全部类型。
- dry-run 输出的源目录和目标目录正确。
- 实际同步命令包含 `--confirm-explicit-sync`。
- 目标路径是 `~/.cc-switch`、`~/.codex`、`~/.claude` 下的对应目录。
- commands 同步会先删除 `~/.codex/commands` 和/或 `~/.claude/commands`，再从仓库 `commands` 目录复制内容。
- hooks 同步会复制 `hooks/claude_code_hook/*.py` 到 `~/.claude/hooks/`，并将 hook 配置合并到 `~/.claude/settings.json`，不覆盖已有的其他配置。

## 常见失败原因

- 把“添加同步 skill”误解成“现在执行同步”。
- 用户只是在讨论规则，但 agent 自主触发了删除和复制。
- 未 dry-run 就直接删除目标目录。
- 目标路径拼写未确认，误删或复制到错误目录。
- 未使用 `--confirm-explicit-sync`，脚本会拒绝执行实际同步。
