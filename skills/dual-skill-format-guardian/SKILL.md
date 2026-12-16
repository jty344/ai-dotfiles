---
name: dual-skill-format-guardian
description: 在创建、审查、迁移或修改任何 skill 时，确保 skill 的目录结构和 SKILL.md 格式同时兼容 Claude Code 和 Codex。
---

# 双端 Skill 格式守卫

当你创建、审查、迁移或修改 skill 时，必须确保最终结果同时兼容 Claude Code 和 Codex。

优先使用两者都支持的最小公共格式，不要引入只属于某个平台的特殊字段或假设。

## 核心规则

一个兼容的 skill 必须是一个目录，并且目录内必须包含顶层 `SKILL.md` 文件。

推荐结构：

```text
skill-name/
└── SKILL.md
```

只有在确实需要时，才添加辅助目录：

```text
skill-name/
├── SKILL.md
├── scripts/
├── references/
└── assets/
```

不要让 skill 的正常工作依赖某个平台专属的文件。

## 必需的 SKILL.md 格式

`SKILL.md` 必须从 YAML frontmatter 开始。

只使用 Claude Code 和 Codex 都支持的基础字段，除非用户明确要求添加平台专属字段。

标准格式：

```yaml
---
name: skill-name
description: 说明这个 skill 做什么，以及什么时候应该使用它。
---
```

规则：

1. `name` 必须和 skill 目录名一致。
2. `name` 使用小写 kebab-case。
3. `name` 只使用小写英文字母、数字和连字符。
4. 不要在 `name` 中使用空格、下划线、大写字母、点号或中文。
5. `description` 必须同时说明：
   - 这个 skill 做什么
   - 什么时候应该触发或使用它
6. `description` 应该简洁，避免过长。
7. 详细行为写在 Markdown 正文中，不要塞进 frontmatter。
8. 不要添加非通用字段，例如：
   - `version`
   - `tools`
   - `allowed-tools`
   - `model`
   - `permissions`
   - `tags`
   - `author`

除非用户明确接受该 skill 不再保持严格的双端兼容性。

## 正文编写要求

frontmatter 后面写正常 Markdown 指令。

一个兼容的 skill 正文应该包含：

1. 目的
2. 触发条件
3. 操作流程
4. 输出格式
5. 校验清单
6. 常见失败原因

指令应尽量明确、可执行。

不要依赖只有 Claude Code 或只有 Codex 才支持的行为。

## 修改已有 skill 时

在修改前，先检查：

1. 目录名是什么。
2. 主文件是否精确命名为 `SKILL.md`。
3. YAML frontmatter 是否从第一行开始。
4. `name` 是否和目录名一致。
5. `description` 是否足够具体，能够准确触发。
6. 是否加入了平台专属字段或平台专属假设。

如果发现不兼容，应优先修复格式问题，除非用户明确要求编写平台专属 skill。

## 兼容性检查清单

最终输出任何 skill 前，必须检查：

- [ ] skill 位于一个独立目录中。
- [ ] 主文件名精确为 `SKILL.md`。
- [ ] `SKILL.md` 第一行就是 YAML frontmatter 的 `---`。
- [ ] frontmatter 包含 `name`。
- [ ] frontmatter 包含 `description`。
- [ ] `name` 和目录名一致。
- [ ] `name` 是小写 kebab-case。
- [ ] `description` 说明了 skill 做什么。
- [ ] `description` 说明了什么时候使用该 skill。
- [ ] Markdown 正文包含实际操作规则。
- [ ] 可选目录只在确实需要时才出现。
- [ ] 没有依赖 Claude Code 专属或 Codex 专属的元数据。

## 输出要求

当用户要求创建 skill 时，输出：

1. 推荐目录名。
2. 完整的 `SKILL.md` 内容。
3. 只有在必要时，才输出额外辅助文件。

当用户要求修改 skill 时，输出：

1. 如果是在现有仓库中修改，优先输出 patch 或 diff。
2. 如果用户需要复制粘贴，输出完整修正后的 `SKILL.md`。

## 修复规则

如果一个 skill 没有被加载或没有被识别，优先检查这些问题：

1. 文件名错误，例如 `skill.md`、`Skill.md` 或 `README.md`。
2. 缺少 YAML frontmatter。
3. YAML 语法错误。
4. 缺少 `name` 或 `description`。
5. 目录名和 `name` 不一致。
6. `name` 含有不推荐的字符。
7. `description` 太模糊、太长，或者没有说明触发条件。
8. skill 放错了当前工具的 skills 目录。
9. 添加 skill 后，当前工具没有重新加载或重启。

在这些基础格式问题检查完之前，不要急着重写整个 skill。
