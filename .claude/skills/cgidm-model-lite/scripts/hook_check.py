#!/usr/bin/env python3
"""Claude Code hook: run check_model.py on model.json automatically.

Small local models never call Bash on their own, so the check has to run itself. Register
in the workspace's .claude/settings.json (hooks.json next to this file holds this block):

  {"hooks": {
    "PreToolUse":  [{"matcher": "Write", "hooks": [{"type": "command",
        "command": "python3 .claude/skills/cgidm-model-lite/scripts/hook_check.py"}]}],
    "PostToolUse": [{"matcher": "Edit", "hooks": [{"type": "command",
        "command": "python3 .claude/skills/cgidm-model-lite/scripts/hook_check.py"}]}]}}

PreToolUse / Write of model.json: the content is checked BEFORE it is written. If it fails,
the write is denied and the problems become the tool result the model reads, so it has to
write again. After MAX_DENIALS denials the write is let through (no endless loop).
PostToolUse / Edit of model.json: the edited file is checked; problems are returned as a
block decision.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

MAX_DENIALS = 3
CHECK = Path(__file__).with_name("check_model.py")


def run_check(model: Path, question: Path) -> tuple[bool, str]:
    cmd = [sys.executable, str(CHECK), str(model)]
    if question.exists():
        cmd += ["--question", str(question)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def main() -> None:
    try:
        ev = json.load(sys.stdin)
    except json.JSONDecodeError:
        return
    cwd = Path(ev.get("cwd") or ".")
    inp = ev.get("tool_input") or {}
    path = Path(inp.get("file_path") or "")
    if path.name != "model.json":
        return
    if not path.is_absolute():
        path = cwd / path
    question = path.parent / "question.md"

    if ev.get("hook_event_name") == "PreToolUse":
        state = cwd / ".claude" / ".check_denials"
        denials = int(state.read_text()) if state.exists() else 0
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td) / "model.json"
            tmp.write_text(inp.get("content") or "")
            ok, out = run_check(tmp, question)
        if ok or denials >= MAX_DENIALS:
            return  # allow the write
        state.parent.mkdir(exist_ok=True)
        state.write_text(str(denials + 1))
        msg = (f"model.json was NOT written: check_model.py found problems. Fix them and call "
               f"Write again with the corrected model.\n{out}")
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                                 "permissionDecision": "deny",
                                                 "permissionDecisionReason": msg}}))
        return

    if not path.exists():
        return
    ok, out = run_check(path, question)
    if ok:
        return
    msg = f"check_model.py found problems in model.json after your edit. Fix them:\n{out}"
    print(json.dumps({"decision": "block", "reason": msg,
                      "hookSpecificOutput": {"hookEventName": "PostToolUse",
                                             "additionalContext": msg}}))


if __name__ == "__main__":
    main()
