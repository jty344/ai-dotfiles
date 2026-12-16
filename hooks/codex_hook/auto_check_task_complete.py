#!/usr/bin/env python3
"""Codex Stop hook：在 agent 停止前最多询问 3 次任务是否完成。"""
import json
import os
import re
import sys
from pathlib import Path


DEFAULT_MAX_ASK_COUNT = 3
CONFIRM_PHRASE = "确认完成任务"
STATE_FILE_PREFIX = "codex_stop_check_"
TRANSCRIPT_TAIL_BYTES = 1024 * 64

QUESTION_TEXT = (
    "是否已经完整完成了任务? "
    "如果确认已经完整完成任务, 回复内容中必须包含固定短语\"确认完成任务\"。"
    "这个短语必须一字不差, 不要增减字符, 不要使用近义表达; "
    "只有包含完全一致的\"确认完成任务\"才会被视为完成。"
)


def log(message):
    print(message, file=sys.stderr)


def output(result):
    json.dump(result, sys.stdout, ensure_ascii=False)
    sys.stdout.flush()


def read_stdin_json():
    try:
        raw = sys.stdin.read()
        if not raw:
            return {}
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return {}


def repo_root():
    return Path(__file__).resolve().parents[2]


def state_dir():
    configured = os.environ.get("CODEX_STOP_CHECK_STATE_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    return repo_root()


def safe_name(value):
    value = value or "unknown"
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", value)
    value = value.strip("._-")
    return (value or "unknown")[:160]


def state_file_path(session_id):
    return state_dir() / "{}{}.json".format(STATE_FILE_PREFIX, safe_name(session_id))


def default_state(turn_id):
    return {
        "turn_id": turn_id,
        "ask_count": 0,
        "confirmed": False,
        "exhausted": False,
    }


def load_state(session_id, turn_id):
    path = state_file_path(session_id)
    if not path.exists():
        return default_state(turn_id)

    try:
        with open(str(path), "r", encoding="utf-8") as f:
            state = json.load(f)
    except (json.JSONDecodeError, OSError, ValueError):
        return default_state(turn_id)

    if state.get("turn_id") != turn_id:
        return default_state(turn_id)

    state.setdefault("ask_count", 0)
    state.setdefault("confirmed", False)
    state.setdefault("exhausted", False)
    return state


def save_state(session_id, state):
    path = state_file_path(session_id)
    with open(str(path), "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)
        f.write("\n")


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

    for key in ("last_assistant_message", "last_content", "last_message", "last_response"):
        if key in record:
            text = content_to_text(record.get(key))
            if text:
                return text

    message = record.get("message")
    if isinstance(message, dict):
        text = content_to_text(message.get("content"))
        if text:
            return text

    for key in ("content", "summary", "output", "result"):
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


def get_last_assistant_text(stdin_data):
    text = extract_message_text(stdin_data)
    if text:
        return text

    transcript_path = stdin_data.get("transcript_path") or stdin_data.get("transcript")
    if transcript_path:
        return extract_last_transcript_text(transcript_path)

    return ""


def get_max_ask_count():
    value = os.environ.get("CODEX_STOP_CHECK_MAX", str(DEFAULT_MAX_ASK_COUNT))
    try:
        max_count = int(value)
    except ValueError:
        return DEFAULT_MAX_ASK_COUNT
    return max(1, max_count)


def build_output(message):
    return {
        "decision": "block",
        "reason": message,
    }


def main():
    stdin_data = read_stdin_json()
    event = str(stdin_data.get("hook_event_name") or "")
    session_id = stdin_data.get("session_id") or "unknown"
    turn_id = stdin_data.get("turn_id") or "unknown"
    max_count = get_max_ask_count()

    log("[codex-stop-check] event={} session={} turn={}".format(event, session_id, turn_id))

    if event.lower() != "stop":
        output({})
        return

    state = load_state(session_id, turn_id)
    last_text = get_last_assistant_text(stdin_data)

    if state.get("confirmed"):
        log("[codex-stop-check] turn already confirmed, allowing stop")
        output({})
        return

    if state.get("ask_count", 0) > 0 and CONFIRM_PHRASE in last_text:
        state["confirmed"] = True
        save_state(session_id, state)
        log("[codex-stop-check] confirmation phrase found after question, allowing stop")
        output({})
        return

    if state.get("exhausted") or state.get("ask_count", 0) >= max_count:
        state["exhausted"] = True
        save_state(session_id, state)
        log("[codex-stop-check] max ask count reached, allowing stop")
        output({})
        return

    state["ask_count"] = state.get("ask_count", 0) + 1
    save_state(session_id, state)

    message = "{}\n自动确认 {}/{}。".format(QUESTION_TEXT, state["ask_count"], max_count)
    log("[codex-stop-check] blocking stop with task-completion question")
    output(build_output(message))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        log("[codex-stop-check] error: {}".format(exc))
        output({})
