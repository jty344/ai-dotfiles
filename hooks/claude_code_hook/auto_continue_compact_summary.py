#!/usr/bin/env python3
"""Claude Code hook：在 Stop/SubagentStop 事件上自动继续。

触发后返回 Stop/SubagentStop 阻塞决策，让 Claude Code 继续执行下一步任务，
而不是结束当前轮次。

通过状态跟踪限制连续自动继续次数，避免无限循环。

Hook 输入：
  session_id                 - 唯一会话标识
  hook_event_name            - 事件名称（Stop、SubagentStop 等）

环境变量：
  CLAUDE_AUTO_CONTINUE_MAX   - 阻塞前允许的最大连续自动继续次数（默认：10）
  CLAUDE_AUTO_CONTINUE_MODE  - "block" 表示遵守上限，"unlimited" 表示忽略上限
"""
import json
import os
import sys
import tempfile
from pathlib import Path


TRANSCRIPT_TAIL_BYTES = 1024 * 64

SUMMARY_MARKERS = (
    "<summary",
    "</summary>",
    "<analysis",
    "</analysis>",
    "compact summary",
    "conversation summary",
    "context summary",
    "context compression",
    "summarized below",
    "key technical concepts",
    "上下文摘要",
    "压缩摘要",
    "会话摘要",
    "上下文压缩",
)

REQUEST_INTENT_KEYWORDS = (
    "primary request",
    "request and intent",
    "initial request",
    "original request",
    "user request",
    "user asked",
    "user clarified",
    "用户请求",
    "用户要求",
    "初始请求",
    "主要请求",
    "任务意图",
)

STATUS_KEYWORDS = (
    "current status",
    "current state",
    "current work",
    "in progress",
    "pending tasks",
    "progress",
    "completed",
    "done",
    "当前状态",
    "当前工作",
    "当前进展",
    "已完成",
    "处理进展",
    "待办",
)

NEXT_STEP_KEYWORDS = (
    "next step",
    "next steps",
    "optional next step",
    "remaining",
    "continue",
    "follow-up",
    "下一步",
    "后续步骤",
    "剩余任务",
    "继续",
)

CONTEXT_KEYWORDS = (
    "important context",
    "relevant files",
    "files and code sections",
    "files mentioned",
    "execution constraint",
    "constraints",
    "open issues",
    "all user messages",
    "errors and fixes",
    "problem solving",
    "test report files",
    "关键上下文",
    "相关文件",
    "执行约束",
    "约束",
    "风险",
)


def log(msg):
    print(msg, file=sys.stderr)


def read_stdin_json():
    try:
        data = json.loads(sys.stdin.read())
        return data
    except (json.JSONDecodeError, ValueError):
        return {}


def state_file_path(session_id):
    return Path(tempfile.gettempdir()) / "claude_auto_continue_state_{}.json".format(session_id)


def load_state(session_id):
    path = state_file_path(session_id)
    if not path.exists():
        return {"auto_continue_count": 0, "blocked": False}
    try:
        with open(str(path), "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {"auto_continue_count": 0, "blocked": False}


def save_state(session_id, state):
    path = state_file_path(session_id)
    with open(str(path), "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def output(result):
    json.dump(result, sys.stdout)
    sys.stdout.flush()


def build_output(message):
    """构造 Stop/SubagentStop 决策输出。

    Stop/SubagentStop hook 通过阻塞停止并返回 reason 来继续执行。
    Claude Code 会把 reason 作为下一条指令回传给模型。
    """
    return {
        "decision": "block",
        "reason": message,
    }


def content_to_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = [content_to_text(item) for item in value]
        return "\n".join(part for part in parts if part)
    if isinstance(value, dict):
        parts = []
        for key in ("text", "content", "summary", "reason", "output", "result"):
            if key in value:
                text = content_to_text(value.get(key))
                if text:
                    parts.append(text)
        return "\n".join(parts)
    return ""


def extract_message_text(record):
    if not isinstance(record, dict):
        return ""

    message = record.get("message")
    if isinstance(message, dict):
        text = content_to_text(message.get("content"))
        if text:
            return text
    else:
        text = content_to_text(message)
        if text:
            return text

    for key in ("last_assistant_message", "last_content", "last_message", "last_response", "content", "summary", "output", "result"):
        if key in record:
            text = content_to_text(record.get(key))
            if text:
                return text

    return ""


def read_transcript_tail(transcript_path):
    try:
        path = Path(transcript_path).expanduser()
        if not path.exists():
            return ""
        with open(str(path), "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - TRANSCRIPT_TAIL_BYTES))
            data = f.read()
        return data.decode("utf-8", "replace")
    except (OSError, UnicodeError):
        return ""


def extract_last_transcript_text(transcript_path):
    tail = read_transcript_tail(transcript_path)
    if not tail:
        return ""

    for line in reversed(tail.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except (json.JSONDecodeError, ValueError):
            continue
        text = extract_message_text(record)
        if text:
            return text

    return tail[-TRANSCRIPT_TAIL_BYTES:]


def get_last_content(stdin_data):
    text = extract_message_text(stdin_data)
    if text:
        return text

    for key in ("transcript_path", "transcript"):
        transcript_path = stdin_data.get(key)
        if transcript_path:
            text = extract_last_transcript_text(transcript_path)
            if text:
                return text

    return ""


def has_any_keyword(text, keywords):
    return any(keyword in text for keyword in keywords)


def looks_like_compact_summary(text):
    if not text:
        return False

    text = text.lower()
    score = 0
    groups = 0

    for weight, keywords in (
        (2, SUMMARY_MARKERS),
        (2, REQUEST_INTENT_KEYWORDS),
        (1, STATUS_KEYWORDS),
        (1, NEXT_STEP_KEYWORDS),
        (1, CONTEXT_KEYWORDS),
    ):
        if has_any_keyword(text, keywords):
            score += weight
            groups += 1

    return score >= 4 and groups >= 2


def main():
    stdin_data = read_stdin_json()
    session_id = stdin_data.get("session_id") or os.environ.get("CLAUDE_SESSION_ID", "unknown")
    event = stdin_data.get("hook_event_name") or os.environ.get("CLAUDE_HOOK_EVENT", "unknown")
    max_count = int(os.environ.get("CLAUDE_AUTO_CONTINUE_MAX", "10"))
    mode = os.environ.get("CLAUDE_AUTO_CONTINUE_MODE", "block")

    log("[hook] event={} session={} stdin={}".format(event, session_id, json.dumps(stdin_data, ensure_ascii=False)))

    state = load_state(session_id)

    # Handle mode
    if mode == "reset":
        state = {"auto_continue_count": 0, "blocked": False}
        save_state(session_id, state)
        log("[hook] state reset")

    # Only respond to Stop and SubagentStop
    if event not in ("Stop", "SubagentStop"):
        output({})
        return

    last_content = get_last_content(stdin_data)
    if not looks_like_compact_summary(last_content):
        log("[hook] no compact-summary keywords in last content, ignoring {}".format(event))
        output({})
        return

    # If blocked and not SubagentStop, stay silent
    if state.get("blocked") and event != "SubagentStop":
        log("[hook] blocked, ignoring {}".format(event))
        output({})
        return

    # SubagentStop can reactivate a blocked parent
    if event == "SubagentStop" and state.get("blocked"):
        state["blocked"] = False
        state["auto_continue_count"] = max(0, state["auto_continue_count"] - 2)
        log("[hook] SubagentStop reactivated blocked parent, count={}".format(state["auto_continue_count"]))

    # Check limit (only in "block" mode)
    if mode == "block" and state["auto_continue_count"] >= max_count:
        state["blocked"] = True
        save_state(session_id, state)
        log("[hook] reached max auto-continue count ({}), blocking".format(max_count))
        output(build_output(
            "[HOOK: AUTO-CONTINUE LIMIT]\n"
            "已达到连续自动继续上限 ({} 次)。请停下来向用户汇报当前进展，"
            "等待用户确认后再继续。".format(max_count)
        ))
        return

    # Build continue message based on event
    state["auto_continue_count"] = state.get("auto_continue_count", 0) + 1
    count = state["auto_continue_count"]
    save_state(session_id, state)

    if event == "SubagentStop":
        subagent_name = stdin_data.get("agent_type") or stdin_data.get("subagent_name", "unknown")
        message = (
            "[HOOK: SUBAGENT-STOP] 子 agent '{}' 已完成。\n"
            "请立即继续执行下一个合理步骤。\n"
            "不要停止，也不要等待用户确认。\n"
            "如果被中断的任务原本由 agent 执行，必须继续交给 agent 执行，"
            "禁止主 agent 代为执行。\n"
            "自动继续 {}/{}。".format(subagent_name, count, max_count)
        )
    else:
        message = (
            "[HOOK: AUTO-CONTINUE] (count {}/{})\n"
            "请立即继续执行下一个合理步骤。\n"
            "不要停止，也不要等待用户确认。\n"
            "如果仍有剩余任务，请继续处理下一项。\n"
            "如果被中断的任务原本由 agent 执行，必须继续交给 agent 执行，"
            "禁止主 agent 代为执行。".format(count, max_count)
        )

    log("[hook] blocking stop with reason: {}".format(message))
    output(build_output(message))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log("[hook] error: {}".format(e))
        output({})
