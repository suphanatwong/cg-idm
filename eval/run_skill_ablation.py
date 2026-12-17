"""Skill ablation: Claude Code (headless) on every eval case under three conditions.

Conditions (what the agent's workspace contains besides question.md):
    no_skill     nothing: Claude answers from its own knowledge
    skill        .claude/skills/cgidm-model-builder/SKILL.md only (instructions, no
                 references, no scripts, no cgidm library)
    skill_full   the whole skill (SKILL.md + references/ + scripts/) plus a copy of the
                 cgidm/ library and eval/scoring.py so the scripts run. No eval cases,
                 keys or results are copied.
    lite         .claude/skills/cgidm-model-lite/SKILL.md only: the short 4-step skill for
                 small local models
    lite_full    the lite skill with its scripts/ (check_model.py) plus cgidm/ and
                 eval/scoring.py
    lite_hook    lite_full plus .claude/settings.json with the skill's hooks.json: a
                 PostToolUse hook runs check_model.py on every write of model.json and
                 feeds the problems back (small models never call Bash themselves)
    route        .claude/skills/cgidm-model-route: the LLM parses the question into
                 spec.json, a hook routes it to a template (cgidm select + build) and feeds
                 the template back as the reference model, then checks model.json

Every run gets a fresh workspace OUTSIDE the repo (so the repo's .claude/ and CLAUDE.md are
not picked up), the same prompt, and is scored with eval/scoring.py:score (same as run_eval) against key.json.

Usage:
    python3 eval/run_skill_ablation.py                         # all cases x 3 conditions
    python3 eval/run_skill_ablation.py lab3_1_malaria --conditions skill,skill_full
    python3 eval/run_skill_ablation.py --repeats 3 --jobs 4 --model sonnet
    python3 eval/run_skill_ablation.py --backend ollama --model qwen3-4b-32k --jobs 1
    python3 eval/run_skill_ablation.py --invoke natural          # let the agent decide to use it
    python3 eval/run_skill_ablation.py --status [folder]       # progress / summary table

Output: eval/results/skill_<timestamp>_<model>/<condition>/<case>_r<i>/
    result.json (score, cost, turns, tools, skill_invoked), model.json, transcript.jsonl,
    stderr.txt;  plus summary.json / summary.md at the top.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "eval"))

from cgidm.schema import ModelSpec, ProblemSpec  # noqa: E402
from cgidm.verify import verify  # noqa: E402
from scoring import normalize_output, score  # noqa: E402
from structural_score import structural_score  # noqa: E402

CASES = REPO / "eval" / "cases"
RESULTS = REPO / "eval" / "results"
SKILL = REPO / ".claude" / "skills" / "cgidm-model-builder"
LITE = REPO / ".claude" / "skills" / "cgidm-model-lite"
ROUTE = REPO / ".claude" / "skills" / "cgidm-model-route"
CONDITIONS = ["no_skill", "skill", "skill_full", "lite", "lite_full", "lite_hook", "route"]
# condition -> (skill folder, whether its references/scripts and the library are copied)
COND_SKILL = {"skill": (SKILL, False), "skill_full": (SKILL, True),
              "lite": (LITE, False), "lite_full": (LITE, True), "lite_hook": (LITE, True),
              "route": (ROUTE, True)}

PROMPT = """\
The file question.md in the current directory contains an infectious-disease modelling \
question. Build the compartmental ODE model it asks for.

When you are done, write the final model to model.json in the current directory, in exactly \
this JSON format (sympy expression syntax: * for products, no LaTeX):

{"compartments": ["S", "I", "R"],
 "parameters": {"beta": "transmission rate", "gamma": "recovery rate"},
 "ode": {"dS": "-beta*S*I/N", "dI": "beta*S*I/N - gamma*I", "dR": "gamma*I"}}

Use the symbols the question asks for. Work only inside the current directory.
"""

# --question-in-prompt: the question text itself is in the prompt (question.md stays in the
# workspace too), so a run cannot fail by never opening the file
PROMPT_Q = """\
Here is an infectious-disease modelling question (also saved as question.md in the current \
directory):

<question>
{question}
</question>

Build the compartmental ODE model it asks for.

When you are done, write the final model to model.json in the current directory, in exactly \
this JSON format (sympy expression syntax: * for products, no LaTeX):

{{"compartments": ["S", "I", "R"],
 "parameters": {{"beta": "transmission rate", "gamma": "recovery rate"}},
 "ode": {{"dS": "-beta*S*I/N", "dI": "beta*S*I/N - gamma*I", "dR": "gamma*I"}}}}

Use the symbols the question asks for. Work only inside the current directory.
"""


def question_text(case: Path, a) -> str:
    """The question as the agent gets it: whole, or (--question-part first) only its first
    paragraph, the task statement without the assumptions and the symbol list."""
    q = (case / "question.md").read_text().strip()
    if getattr(a, "question_part", "full") == "first":
        q = q.split("\n\n", 1)[0].strip()
    return q + "\n"


def make_prompt(case: Path, a) -> str:
    if getattr(a, "question_in_prompt", False):
        return PROMPT_Q.format(question=question_text(case, a).strip())
    return PROMPT


def skill_hash(folder: Path) -> str:
    """Short hash of a skill's SKILL.md + scripts, to tell skill versions apart in results."""
    import hashlib
    h = hashlib.sha256()
    for f in sorted([folder / "SKILL.md", folder / "hooks.json",
                     *(folder / "scripts").glob("*.py")]):
        if f.exists():
            h.update(f.read_bytes())
    return h.hexdigest()[:10]


def setup_workspace(ws: Path, case: Path, cond: str, qtext: str) -> None:
    (ws / "question.md").write_text(qtext)
    if cond == "no_skill":
        return
    src, full = COND_SKILL[cond]
    dst = ws / ".claude" / "skills" / src.name
    dst.mkdir(parents=True)
    shutil.copy(src / "SKILL.md", dst / "SKILL.md")
    if full:
        ign = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")
        for sub in ("references", "scripts"):
            if (src / sub).is_dir():
                shutil.copytree(src / sub, dst / sub, ignore=ign)
        shutil.copytree(REPO / "cgidm", ws / "cgidm", ignore=ign)
        if cond in ("lite_hook", "route"):
            shutil.copy(src / "hooks.json", ws / ".claude" / "settings.json")
        (ws / "eval").mkdir()
        shutil.copy(REPO / "eval" / "scoring.py", ws / "eval" / "scoring.py")
        if cond == "route":  # compare_ref.py checks model.json against the routed template
            shutil.copy(REPO / "eval" / "structural_score.py", ws / "eval")


def parse_transcript(path: Path) -> dict:
    """Pull cost, turns, tool use and skill invocation out of the stream-json transcript."""
    tools, skills, final, max_in, calls = Counter(), [], {}, 0, 0
    # lite_hook: how often the check hook rejected a write / flagged an edit
    hook = {"hook_denials": 0, "hook_edit_flags": 0, "route_calls": 0, "templates": []}
    for line in path.read_text().splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "assistant":
            u = ev.get("message", {}).get("usage") or {}
            n_in = sum(u.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens",
                                                  "cache_creation_input_tokens"))
            if n_in:
                calls += 1
                max_in = max(max_in, n_in)
            for blk in ev.get("message", {}).get("content", []):
                if blk.get("type") == "tool_use":
                    tools[blk["name"]] += 1
                    if blk["name"] == "Skill":
                        skills.append(blk.get("input", {}).get("skill"))
        elif ev.get("type") == "user":
            for blk in ev.get("message", {}).get("content", []) or []:
                if isinstance(blk, dict) and blk.get("type") == "tool_result":
                    txt = json.dumps(blk.get("content"))
                    hook["hook_denials"] += "model.json was NOT written: check_model" in txt
                    hook["hook_edit_flags"] += "found problems in model.json after your" in txt
        if ev.get("type") in ("user", "system") or "attachment" in ev:
            raw = json.dumps(ev)  # route skill: the hook's [router] message, wherever it lands
            if "[router] spec.json was routed" in raw:
                hook["route_calls"] += 1
                m = re.search(r"TEMPLATE: ([^\\\n\"]+)", raw)
                if m:
                    hook["templates"].append(m.group(1).strip())
        if ev.get("type") == "result":
            final = ev
    usage = final.get("usage") or {}
    return {**hook, "cost_usd": final.get("total_cost_usd"), "num_turns": final.get("num_turns"),
            "input_tokens": sum(usage.get(k) or 0 for k in ("input_tokens",
                                "cache_read_input_tokens", "cache_creation_input_tokens")),
            "output_tokens": usage.get("output_tokens"), "max_call_input_tokens": max_in,
            "duration_s": round((final.get("duration_ms") or 0) / 1000, 1),
            "is_error": final.get("is_error"), "result_subtype": final.get("subtype"),
            "tools": dict(tools), "skills_invoked": skills,
            "skill_tool_used": any(s and "cgidm" in s for s in skills),
            "final_text": (final.get("result") or "")[-2000:]}


def load_model_json(text: str) -> tuple[dict, list[str]]:
    """Strict JSON, with one lenient retry: some local models emit the tool argument with
    literal backslash-n sequences instead of newlines (an encoding slip, not a modelling
    error). Anything else that is not valid JSON (e.g. a missing comma) still fails."""
    try:
        return json.loads(text), []
    except json.JSONDecodeError:
        if "\\n" not in text:
            raise
        return json.loads(text.replace("\\n", "\n")), ["literal \\n escapes -> newlines"]


def score_model_file(mfile: Path, key: ModelSpec, gold: ProblemSpec, res: dict) -> None:
    for k in ("error", "model", "output_fixes", "issues"):
        if k == "error" and not str(res.get("error", "")).startswith("scoring"):
            continue
        res.pop(k, None)
    try:
        raw, fixes0 = load_model_json(mfile.read_text())
        d, fixes = normalize_output(raw)
        m = ModelSpec.from_dict(d)
        issues = verify(m, gold)
        sc = score(m, key, issues)
        try:  # notation-free: same model family as the key under some renaming
            st = structural_score(m, key)
        except Exception as e:  # noqa: BLE001
            st = {"structural_correct": False, "reason": f"{type(e).__name__}: {e}"}
        sc["structural_correct"] = st["structural_correct"]
        sc["structural"] = st
        res.update(model=m.to_dict(), output_fixes=fixes0 + fixes, issues=issues, score=sc)
    except Exception as e:  # noqa: BLE001
        res["error"] = f"scoring: {type(e).__name__}: {e}"
        res["score"] = {"model_correct": False, "ode_correct": 0,
                        "ode_total": len(key.compartments), "verified": False}


def rescore(folder: Path) -> None:
    """Re-score every saved model.json in a results folder with the current rules."""
    changed = 0
    for rp in sorted(folder.glob("*/*/result.json")):
        res = json.loads(rp.read_text())
        mfile = rp.parent / "model.json"
        if not mfile.exists():
            continue
        case = CASES / res["case"]
        key = ModelSpec.from_dict(json.loads((case / "key.json").read_text()))
        gold = ProblemSpec.from_dict(json.loads((case / "expected_spec.json").read_text()))
        before = bool(res.get("score", {}).get("model_correct"))
        score_model_file(mfile, key, gold, res)
        after = bool(res["score"].get("model_correct"))
        if before != after:
            changed += 1
            print(f"  {rp.parent.relative_to(folder)}: {before} -> {after}")
        rp.write_text(json.dumps(res, indent=2, default=str))
    print(f"{folder.name}: rescored, {changed} outcome(s) changed")


def run_one(case: Path, cond: str, rep: int, out: Path, a) -> dict:
    rdir = out / cond / f"{case.name}_r{rep}"
    rdir.mkdir(parents=True, exist_ok=True)
    key = ModelSpec.from_dict(json.loads((case / "key.json").read_text()))
    gold = ProblemSpec.from_dict(json.loads((case / "expected_spec.json").read_text()))
    res: dict = {"case": case.name, "condition": cond, "repeat": rep}
    # neutral name: the cwd is shown to the agent, so it must not reveal condition or case
    ws = Path(tempfile.mkdtemp(prefix="run_"))
    try:
        setup_workspace(ws, case, cond, question_text(case, a))
        prompt = make_prompt(case, a)
        if cond != "no_skill" and a.invoke == "forced":
            prompt = f"/{COND_SKILL[cond][0].name} {prompt}"
        res["invoke"] = a.invoke
        cmd = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose",
               "--permission-mode", "acceptEdits", "--strict-mcp-config",
               "--no-session-persistence",
               "--allowedTools", "Bash(python3:*)", "Bash(python:*)", "Bash(ls:*)",
               "Bash(cat:*)", "Read", "Write", "Edit", "Glob", "Grep", "Skill",
               "--disallowedTools", "WebSearch", "WebFetch", "Agent"]
        if a.model:
            cmd += ["--model", a.model]
        if a.effort:
            cmd += ["--effort", a.effort]
        if a.max_budget:
            cmd += ["--max-budget-usd", str(a.max_budget)]
        env = {**os.environ, "CGIDM_ROOT": str(ws)}  # scripts must not find the real repo
        if a.backend == "ollama":  # Ollama's Anthropic-compatible /v1/messages endpoint
            env.update(ANTHROPIC_BASE_URL=a.ollama_url, ANTHROPIC_AUTH_TOKEN="ollama",
                       ANTHROPIC_API_KEY="", ANTHROPIC_DEFAULT_HAIKU_MODEL=a.model,
                       ANTHROPIC_DEFAULT_SONNET_MODEL=a.model,
                       ANTHROPIC_DEFAULT_OPUS_MODEL=a.model, ANTHROPIC_SMALL_FAST_MODEL=a.model,
                       CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
        t0 = time.perf_counter()
        with open(rdir / "transcript.jsonl", "w") as fo, open(rdir / "stderr.txt", "w") as fe:
            try:
                p = subprocess.run(cmd, cwd=ws, stdout=fo, stderr=fe, env=env,
                                   timeout=a.timeout, stdin=subprocess.DEVNULL)
                res["exit_code"] = p.returncode
            except subprocess.TimeoutExpired:
                res["error"] = f"timeout after {a.timeout}s"
        res["wall_s"] = round(time.perf_counter() - t0, 1)
        res.update(parse_transcript(rdir / "transcript.jsonl"))
        res["backend"] = a.backend
        if a.backend == "ollama":
            res["cost_usd"] = None  # the CLI prices unknown models as Claude: meaningless
            res["context_overflow_risk"] = res["max_call_input_tokens"] >= 0.95 * a.num_ctx
        # forced: the slash command injects SKILL.md; natural: only if the agent called Skill
        res["skill_invoked"] = cond != "no_skill" and (a.invoke == "forced"
                                                       or res["skill_tool_used"])
        # leakage check: did the agent touch anything outside its workspace?
        txt = (rdir / "transcript.jsonl").read_text()
        res["mentions_repo_path"] = str(REPO) in txt or "key.json" in txt

        mfile = ws / "model.json"
        if not mfile.exists():
            res.setdefault("error", "no model.json written")
            res["score"] = {"model_correct": False, "ode_correct": 0,
                            "ode_total": len(key.compartments), "verified": False}
        else:
            shutil.copy(mfile, rdir / "model.json")
            score_model_file(mfile, key, gold, res)
        if a.keep_workspaces:
            shutil.copytree(ws, rdir / "workspace", ignore=shutil.ignore_patterns(
                "cgidm", "__pycache__"))
    finally:
        shutil.rmtree(ws, ignore_errors=True)
    (rdir / "result.json").write_text(json.dumps(res, indent=2, default=str))
    return res


def summarize(rows: list[dict]) -> str:
    by = defaultdict(list)
    for r in rows:
        by[r["condition"]].append(r)
    lines = ["| condition | runs | correct | ODEs correct | verified | skill used | "
             "mean cost $ | mean turns | mean time s | errors |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for c in CONDITIONS:
        rs = by.get(c, [])
        if not rs:
            continue
        n = len(rs)
        sc = [r.get("score", {}) for r in rs]
        mean = lambda k: sum(r.get(k) or 0 for r in rs) / n  # noqa: E731
        lines.append(
            f"| {c} | {n} | {sum(bool(s.get('model_correct')) for s in sc)}/{n} | "
            f"{sum(s.get('ode_correct', 0) for s in sc)}/{sum(s.get('ode_total', 0) for s in sc)} | "
            f"{sum(bool(s.get('verified')) for s in sc)}/{n} | "
            f"{sum(bool(r.get('skill_invoked')) for r in rs)}/{n} | {mean('cost_usd'):.3f} | "
            f"{mean('num_turns'):.1f} | {mean('wall_s'):.0f} | "
            f"{sum(bool(r.get('error')) for r in rs)} |")
    cases = sorted({r["case"] for r in rows})
    lines += ["", "| case | " + " | ".join(CONDITIONS) + " |",
              "|---|" + "---|" * len(CONDITIONS)]
    for cs in cases:
        cells = []
        for c in CONDITIONS:
            rs = [r for r in rows if r["case"] == cs and r["condition"] == c]
            cells.append(f"{sum(bool(r.get('score', {}).get('model_correct')) for r in rs)}"
                         f"/{len(rs)}" if rs else "–")
        lines.append(f"| {cs} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def status(folder: str | None) -> None:
    out = Path(folder) if folder else max(RESULTS.glob("skill_*"), key=lambda p: p.stat().st_mtime)
    plan = json.loads((out / "plan.json").read_text()) if (out / "plan.json").exists() else {}
    rows = [json.loads(p.read_text()) for p in out.glob("*/*/result.json")]
    running = [p.parent.relative_to(out) for p in out.glob("*/*/transcript.jsonl")
               if not (p.parent / "result.json").exists()]
    print(f"{out}\ndone {len(rows)}/{plan.get('total', '?')}; running: "
          f"{', '.join(map(str, running)) or 'none'}\n")
    if rows:
        print(summarize(rows))
    fails = [r for r in rows if not r.get("score", {}).get("model_correct")]
    if fails:
        print("\nfailures:")
        for r in sorted(fails, key=lambda r: (r["condition"], r["case"])):
            s = r.get("score", {})
            why = r.get("error") or (f"missing {s.get('compartments_missing')} extra "
                                     f"{s.get('compartments_extra')}; wrong ODEs "
                                     f"{[k for k, v in s.get('ode_match', {}).items() if not v]}")
            print(f"  {r['condition']:<10} {r['case']}_r{r['repeat']}: {why}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("cases", nargs="*")
    ap.add_argument("--conditions", default="no_skill,skill,skill_full")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--model", default=None, help="claude --model (default: CLI default)")
    ap.add_argument("--effort", default=None)
    ap.add_argument("--timeout", type=int, default=1200, help="seconds per run")
    ap.add_argument("--max-budget", type=float, default=None, help="USD cap per run")
    ap.add_argument("--keep-workspaces", action="store_true")
    ap.add_argument("--rescore", nargs="+", metavar="FOLDER",
                    help="re-score saved model.json files in finished folders and exit")
    ap.add_argument("--backend", choices=["anthropic", "ollama"], default="anthropic")
    ap.add_argument("--ollama-url", default="http://localhost:11434")
    ap.add_argument("--num-ctx", type=int, default=32768,
                    help="context length of the Ollama model (for the overflow flag only)")
    ap.add_argument("--invoke", choices=["forced", "natural"], default="forced",
                    help="forced: skill conditions start with /cgidm-model-builder; "
                         "natural: the agent decides whether to use the skill")
    ap.add_argument("--question-in-prompt", action="store_true",
                    help="put the question text in the prompt instead of only naming "
                         "question.md")
    ap.add_argument("--question-part", choices=["full", "first"], default="full",
                    help="first: give only the question's first paragraph (task statement, "
                         "no assumptions or symbols), in question.md and in the prompt")
    ap.add_argument("--status", nargs="?", const="", default=None, metavar="FOLDER")
    a = ap.parse_args()
    if a.rescore:
        for f in a.rescore:
            rescore(Path(f).resolve())
        return
    if a.status is not None:
        return status(a.status or None)

    conds = a.conditions.split(",")
    if bad := set(conds) - set(CONDITIONS):
        sys.exit(f"unknown conditions {sorted(bad)}; choose from {CONDITIONS}")
    cases = [p for p in sorted(CASES.iterdir()) if p.is_dir() and (not a.cases or p.name in a.cases)]
    jobs = [(c, k, r) for r in range(a.repeats) for c in cases for k in conds]
    tag = (a.model or "default").replace(":", "-").replace("/", "-") + f"_{a.invoke}" \
        + ("_qprompt" if a.question_in_prompt else "") \
        + ("_qfirst" if a.question_part == "first" else "")
    out = RESULTS / f"skill_{datetime.now():%Y%m%d_%H%M%S}_{tag}"
    out.mkdir(parents=True)
    (out / "plan.json").write_text(json.dumps(
        {"total": len(jobs), "cases": [c.name for c in cases], "conditions": conds,
         "repeats": a.repeats, "invoke": a.invoke, "backend": a.backend, "num_ctx": a.num_ctx,
         "timeout_s": a.timeout, "workspace_naming": "neutral", "skill_md_sha": {c: skill_hash(COND_SKILL[c][0]) for c in conds if c in COND_SKILL}, "started": datetime.now().isoformat(timespec="seconds"), "model": a.model, "effort": a.effort, "prompt": PROMPT_Q if a.question_in_prompt else PROMPT, "question_in_prompt": a.question_in_prompt, "question_part": a.question_part}, indent=2))
    print(f"{len(jobs)} runs -> {out}", flush=True)

    rows = []
    with ThreadPoolExecutor(a.jobs) as ex:
        futs = {ex.submit(run_one, c, k, r, out, a): (c.name, k, r) for c, k, r in jobs}
        for f in as_completed(futs):
            cs, k, r = futs[f]
            try:
                res = f.result()
            except Exception as e:  # noqa: BLE001
                res = {"case": cs, "condition": k, "repeat": r, "error": repr(e), "score": {}}
            rows.append(res)
            s = res.get("score", {})
            print(f"[{len(rows)}/{len(jobs)}] {k:<10} {cs}_r{r}: "
                  f"{'CORRECT' if s.get('model_correct') else 'wrong'} "
                  f"odes {s.get('ode_correct')}/{s.get('ode_total')} "
                  f"skill={res.get('skill_invoked')} turns={res.get('num_turns')} "
                  f"{res.get('wall_s')}s tok_in={res.get('input_tokens')} "
                  f"{res.get('error') or ''}", flush=True)
    (out / "summary.json").write_text(json.dumps(rows, indent=2, default=str))
    md = summarize(rows)
    (out / "summary.md").write_text(md + "\n")
    print("\n" + md)


if __name__ == "__main__":
    main()
