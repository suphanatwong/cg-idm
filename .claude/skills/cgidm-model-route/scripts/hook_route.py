#!/usr/bin/env python3
"""Claude Code hook for the route skill: runs the deterministic steps itself, so a model
that never calls Bash still gets them.

  spec.json  (PreToolUse Write)        the hook saves the file, runs route.py and returns the
                                       template as the deny reason (the channel that reaches
                                       the model); an identical re-write is let through
  model.json (PreToolUse Write)        check_model.py, then compare_ref.py (same flows as the
                                       routed template, listed interventions present) on the
                                       content BEFORE it is written; problems -> the write is
                                       denied (MAX_DENIALS; invalid JSON up to MAX_JSON_DENIALS)
  model.json (PostToolUse Edit)        check_model.py on the edited file

Register in the workspace's .claude/settings.json (hooks.json next to SKILL.md).
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
MAX_DENIALS = 5        # model.json rejections for modelling problems
MAX_JSON_DENIALS = 8   # invalid JSON is never useful: keep rejecting it longer


def run(script: str, *args: str) -> tuple[bool, str]:
    r = subprocess.run([sys.executable, str(HERE / script), *args],
                       capture_output=True, text=True)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def feed_back(event: str, msg: str) -> None:
    print(json.dumps({"decision": "block", "reason": msg,
                      "hookSpecificOutput": {"hookEventName": event,
                                             "additionalContext": msg}}))


def main() -> None:
    try:
        ev = json.load(sys.stdin)
    except json.JSONDecodeError:
        return
    cwd = Path(ev.get("cwd") or ".")
    event = ev.get("hook_event_name")
    inp = ev.get("tool_input") or {}
    path = Path(inp.get("file_path") or "")
    if not path.is_absolute():
        path = cwd / path
    question = path.parent / "question.md"
    qargs = ["--question", str(question)] if question.exists() else []

    if path.name == "spec.json":
        # Routed on PreToolUse: a deny reason is the one hook channel that reliably reaches
        # the model as the tool result. The hook saves the file itself, so nothing is lost;
        # writing the same content again is let through (no loop).
        if event != "PreToolUse" or ev.get("tool_name") != "Write":
            return
        # always kept in the working folder, wherever the model asked to write it
        path = cwd / "spec.json"
        content = inp.get("content") or ""
        if path.exists() and path.read_text() == content:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        ref = cwd / ".claude" / ".route_ref.json"
        ref.parent.mkdir(exist_ok=True)
        ok, out = run("route.py", str(path), *qargs, "--save-ref", str(ref))
        if ok:
            msg = ("spec.json has been saved as ./spec.json (you do not need to write it "
                   "again). "
                   + out)
        else:
            msg = ("[router] spec.json could not be routed. Fix spec.json (valid JSON, the "
                   f"fields shown in the skill) and write it again.\n{out[-1500:]}")
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                                 "permissionDecision": "deny",
                                                 "permissionDecisionReason": msg}}))
        return

    if path.name != "model.json":
        return
    if event == "PreToolUse":
        state = cwd / ".claude" / ".check_denials"
        denials = int(state.read_text()) if state.exists() else 0
        # Step order: the router must run before model.json. Refused (at most twice) when
        # no spec.json has been written yet.
        spec_state = cwd / ".claude" / ".spec_first_denials"
        spec_denials = int(spec_state.read_text()) if spec_state.exists() else 0
        routed = (cwd / ".claude" / ".route_ref.json").exists()
        if not routed and not (cwd / "spec.json").exists() and spec_denials < 2:
            spec_state.parent.mkdir(exist_ok=True)
            spec_state.write_text(str(spec_denials + 1))
            msg = ("model.json was NOT written: write ./spec.json first (step 2 of the "
                   "skill). The reply to that Write gives the reference model to start "
                   "from; then write model.json.")
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                                     "permissionDecision": "deny",
                                                     "permissionDecisionReason": msg}}))
            return
        content = inp.get("content") or ""
        try:
            json.loads(content)
            valid = True
        except json.JSONDecodeError:
            valid = False
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td) / "model.json"
            tmp.write_text(content)
            ok, out = run("check_model.py", str(tmp), *qargs)
            ref = cwd / ".claude" / ".route_ref.json"
            if valid and ref.exists():
                # reported together with check_model's problems, so the template and
                # intervention hints are not hidden behind a flow-balance error
                ok2, out2 = run("compare_ref.py", str(tmp), str(ref))
                if not ok2:
                    out = ((out + "\n" if not ok else "")
                           + "the model does not keep the reference model from the router:\n"
                           + out2)
                ok = ok and ok2
        if ok or denials >= (MAX_DENIALS if valid else MAX_JSON_DENIALS):
            return
        state.parent.mkdir(exist_ok=True)
        state.write_text(str(denials + 1))
        msg = (f"model.json was NOT written: check_model found problems. Fix them and call "
               f"Write again with the corrected model.\n{out}")
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                                 "permissionDecision": "deny",
                                                 "permissionDecisionReason": msg}}))
    elif event == "PostToolUse" and ev.get("tool_name") == "Edit" and path.exists():
        ok, out = run("check_model.py", str(path), *qargs)
        if not ok:
            feed_back(event, f"check_model found problems in model.json after your edit. "
                             f"Fix them:\n{out}")


if __name__ == "__main__":
    main()
