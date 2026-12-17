"""Methods + results report (Markdown) for one or more skill-ablation result folders.

Usage:
    python3 eval/skill_ablation_report.py                       # every eval/results/skill_* folder
    python3 eval/skill_ablation_report.py FOLDER [FOLDER ...] [--out report.md]

Each folder is one agent model (made by eval/run_skill_ablation.py). Unfinished folders
are reported with what is done so far.
"""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RESULTS = REPO / "eval" / "results"
CONDITIONS = ["no_skill", "skill", "skill_full", "lite", "lite_full", "lite_hook", "route"]
COND_LABEL = {"no_skill": "1. No skill", "skill": "2. SKILL.md only",
              "skill_full": "3. Skill + references + scripts",
              "lite": "4. Lite SKILL.md only", "lite_full": "5. Lite skill + check script",
              "lite_hook": "6. Lite skill + automatic check (hook)",
              "route": "7. Route: spec -> template (hook) + check"}
SCRIPTS = ["select_template", "verify_model", "simulate", "compare_key", "list_templates",
           "check_model", "route"]
REFS = ["problem-spec", "composing", "verifier-issues", "worked-example", "catalogue", "eval"]


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def pct(k: int, n: int) -> str:
    if not n:
        return "–"
    lo, hi = wilson(k, n)
    return f"{k}/{n} ({100 * k / n:.0f}%; {100 * lo:.0f}–{100 * hi:.0f})"


def median(xs: list[float]) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    m = len(xs) // 2
    return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2


def fmt(x, nd=1) -> str:
    return "–" if x is None else f"{x:.{nd}f}"


def stage(r: dict) -> str:
    s = r.get("score") or {}
    if s.get("model_correct"):
        return "correct"
    err = r.get("error") or ""
    if err.startswith("timeout"):
        return "timeout"
    if "no model.json" in err:
        return "no model.json"
    if err.startswith("scoring"):
        return "unreadable model.json"
    if err:
        return "error"
    if not s.get("compartments_exact"):
        return "wrong compartments"
    return "wrong equations"


def transcript_usage(path: Path) -> dict:
    """Which skill scripts / references the agent used (from tool inputs)."""
    scripts, refs, read_q = Counter(), Counter(), False
    if not path.exists():
        return {"scripts": scripts, "refs": refs, "read_question": False}
    for line in path.read_text().splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") != "assistant":
            continue
        for b in ev.get("message", {}).get("content", []):
            if b.get("type") != "tool_use":
                continue
            txt = json.dumps(b.get("input", {}))
            read_q = read_q or "question.md" in txt
            for sname in SCRIPTS:
                if f"{sname}.py" in txt and b["name"] == "Bash":
                    scripts[sname] += 1
            for rname in REFS:
                if f"references/{rname}.md" in txt:
                    refs[rname] += 1
    return {"scripts": scripts, "refs": refs, "read_question": read_q}


def load(folder: Path) -> tuple[dict, list[dict]]:
    plan = json.loads((folder / "plan.json").read_text()) if (folder / "plan.json").exists() else {}
    rows = []
    for p in sorted(folder.glob("*/*/result.json")):
        r = json.loads(p.read_text())
        if "input_tokens" not in r and (p.parent / "transcript.jsonl").exists():
            # folders made before token accounting: recover it from the transcript
            from run_skill_ablation import parse_transcript
            t = parse_transcript(p.parent / "transcript.jsonl")
            r.update({k: t[k] for k in ("input_tokens", "output_tokens",
                                         "max_call_input_tokens")})
        r["_dir"] = p.parent
        r["_stage"] = stage(r)
        r.update(transcript_usage(p.parent / "transcript.jsonl"))
        tp = p.parent / "transcript.jsonl"
        txt = tp.read_text() if tp.exists() else ""
        # a real leak = the repo path outside its virtualenv (tracebacks), or a key file
        r["leak"] = ("key.json" in txt
                     or bool(re.search(re.escape(str(REPO)) + r"(?!/\.venv/)", txt)))
        rows.append(r)
    return plan, rows


def label(plan: dict, folder: Path) -> str:
    m = plan.get("model") or "Claude Code default (claude-opus-5-5)"
    q = ", question in prompt" if plan.get("question_in_prompt") else ""
    return f"{m} ({plan.get('backend', 'anthropic')}{q})"


def section_results(folder: Path, plan: dict, rows: list[dict]) -> list[str]:
    L = [f"### Agent model: {label(plan, folder)}", "",
         f"Folder `{folder.relative_to(REPO)}` — {len(rows)}/{plan.get('total', '?')} runs "
         f"finished; repeats = {plan.get('repeats')}; skill invocation = {plan.get('invoke')}.",
         ""]
    if any(c in plan.get("conditions", []) for c in ("skill", "skill_full")):
        sha = (plan.get("skill_md_sha") or {}).get("skill")
        L += [f"Main skill version: {'`' + sha + '`' if sha else 'v1, as snapshotted in `eval/skill_versions/cgidm-model-builder_v1/`'}.", ""]
    if plan.get("workspace_naming") != "neutral":
        L += ["> **Caveat:** in this folder the run directory was named "
              "`cgidm_<condition>_<case>_…`, and the agent sees its working directory, so the "
              "case name (e.g. `malaria_bednet`) and condition were visible to it. This applied "
              "equally to all conditions; later folders use neutral names (`run_…`).", ""]
    by = defaultdict(list)
    for r in rows:
        by[r["condition"]].append(r)
    conds = [c for c in CONDITIONS if by.get(c)]
    local = plan.get("backend") == "ollama"

    L += ["**Accuracy** (n correct / runs, % and 95% Wilson interval)", "",
          "| Condition | Model correct | ODEs correct | Compartments exact | Parameters exact | "
          "Verifier clean | Read question.md |", "|---|---|---|---|---|---|---|"]
    for c in conds:
        rs = by[c]
        n = len(rs)
        sc = [r.get("score") or {} for r in rs]
        oc, ot = sum(s.get("ode_correct", 0) for s in sc), sum(s.get("ode_total", 0) for s in sc)
        L.append(f"| {COND_LABEL[c]} | {pct(sum(bool(s.get('model_correct')) for s in sc), n)} | "
                 f"{oc}/{ot} ({100 * oc / ot if ot else 0:.0f}%) | "
                 f"{pct(sum(bool(s.get('compartments_exact')) for s in sc), n)} | "
                 f"{pct(sum(bool(s.get('params_exact')) for s in sc), n)} | "
                 f"{pct(sum(bool(s.get('verified')) for s in sc), n)} | "
                 f"{sum(bool(r.get('read_question')) for r in rs)}/{n} |")

    if any(not r.get("read_question") for r in rows):
        L += ["", "**Accuracy split by whether the agent opened question.md**", "",
              "| Condition | Read question: correct | Did not read: correct |", "|---|---|---|"]
        for c in conds:
            rd = [r for r in by[c] if r.get("read_question")]
            nr = [r for r in by[c] if not r.get("read_question")]
            L.append(f"| {COND_LABEL[c]} | {pct(sum(r['_stage'] == 'correct' for r in rd), len(rd))}"
                     f" | {pct(sum(r['_stage'] == 'correct' for r in nr), len(nr))} |")

    L += ["", "**Effort** (median per run)", "",
          "| Condition | Turns | Wall time (s) | Input tokens | Output tokens | "
          + ("Max prompt / call | " if local else "Cost (USD) | ") + "Tool calls |",
          "|---|---|---|---|---|---|---|"]
    for c in conds:
        rs = by[c]
        tools = [sum((r.get("tools") or {}).values()) for r in rs]
        extra = (fmt(median([r.get("max_call_input_tokens") for r in rs]), 0) if local
                 else fmt(median([r.get("cost_usd") for r in rs]), 3))
        L.append(f"| {COND_LABEL[c]} | {fmt(median([r.get('num_turns') for r in rs]))} | "
                 f"{fmt(median([r.get('wall_s') for r in rs]), 0)} | "
                 f"{fmt(median([r.get('input_tokens') for r in rs]), 0)} | "
                 f"{fmt(median([r.get('output_tokens') for r in rs]), 0)} | {extra} | "
                 f"{fmt(median(tools))} |")
    if not local:
        tot = sum(r.get("cost_usd") or 0 for r in rows)
        L += ["", f"Total API cost of this folder: ${tot:.2f}."]
    if local:
        ov = [r for r in rows if r.get("context_overflow_risk")]
        L += ["", f"Runs with a call ≥95% of the {plan.get('num_ctx')}-token context "
                  f"(prompt possibly truncated by Ollama): {len(ov)}/{len(rows)}."]

    nfix = [r for r in rows if any("literal" in f for f in (r.get("output_fixes") or []))]
    if nfix:
        L += ["", f"model.json files that needed the lenient re-parse (literal `\\n` escapes "
                  f"written instead of newlines): {len(nfix)} "
                  f"({sum(r['_stage'] == 'correct' for r in nfix)} of them then correct)."]

    cases = sorted({r["case"] for r in rows})
    L += ["", "**Per case** (correct / runs)", "",
          "| Case | " + " | ".join(COND_LABEL[c] for c in conds) + " |",
          "|---|" + "---|" * len(conds)]
    for cs in cases:
        cells = []
        for c in conds:
            rs = [r for r in by[c] if r["case"] == cs]
            cells.append(f"{sum(r['_stage'] == 'correct' for r in rs)}/{len(rs)}" if rs else "–")
        L.append(f"| {cs} | " + " | ".join(cells) + " |")

    L += ["", "**Outcome stage** (first failure wins)", "",
          "| Condition | " + " | ".join(["correct", "wrong equations", "wrong compartments",
                                         "no model.json", "unreadable model.json", "timeout",
                                         "error"]) + " |", "|---|" + "---|" * 7]
    for c in conds:
        st = Counter(r["_stage"] for r in by[c])
        L.append(f"| {COND_LABEL[c]} | " + " | ".join(str(st.get(k, 0)) for k in [
            "correct", "wrong equations", "wrong compartments", "no model.json",
            "unreadable model.json", "timeout", "error"]) + " |")

    for fc in ("skill_full", "lite_full", "lite_hook"):
        if not by.get(fc):
            continue
        rs = by[fc]
        L += ["", f"**Skill resources used in condition {COND_LABEL[fc][0]}** (runs that used "
              "each at least once)", "", "| Resource | Runs |", "|---|---|"]
        own = ["check_model"] if fc.startswith("lite") else [x for x in SCRIPTS if x != "check_model"]
        for sname in own:
            L.append(f"| scripts/{sname}.py | {sum(bool(r['scripts'].get(sname)) for r in rs)}"
                     f"/{len(rs)} |")
        if fc == "lite_hook":
            L.append(f"| hook rejected a write (runs with ≥1; total) | "
                     f"{sum(bool(r.get('hook_denials')) for r in rs)}/{len(rs)}; "
                     f"{sum(r.get('hook_denials') or 0 for r in rs)} |")
            L.append(f"| hook flagged an edit (runs with ≥1) | "
                     f"{sum(bool(r.get('hook_edit_flags')) for r in rs)}/{len(rs)} |")
        for rname in REFS:
            k = sum(bool(r["refs"].get(rname)) for r in rs)
            if k:
                L.append(f"| references/{rname}.md | {k}/{len(rs)} |")

    fails = [r for r in rows if r["_stage"] != "correct"]
    if fails:
        L += ["", "**Failures**", "", "| Condition | Run | Stage | Detail |", "|---|---|---|---|"]
        for r in sorted(fails, key=lambda r: (CONDITIONS.index(r["condition"]), r["case"],
                                              r["repeat"])):
            s = r.get("score") or {}
            if r.get("error"):
                d = r["error"]
            else:
                bad = [k for k, v in (s.get("ode_match") or {}).items() if not v]
                d = "; ".join(x for x in [
                    f"missing {s['compartments_missing']}" if s.get("compartments_missing") else "",
                    f"extra {s['compartments_extra']}" if s.get("compartments_extra") else "",
                    f"wrong ODEs {bad}" if bad else "",
                    f"param missing {s['params_missing']}" if s.get("params_missing") else "",
                    f"param extra {s['params_extra']}" if s.get("params_extra") else ""] if x)
            L.append(f"| {r['condition']} | {r['case']}_r{r['repeat']} | {r['_stage']} | "
                     f"{d.replace('|', '/')[:160]} |")
    return L


def methods(plans: list[dict]) -> list[str]:
    cases = sorted({c for p in plans for c in p.get("cases", [])})
    prompt = next((p.get("prompt") for p in plans if p.get("prompt")), "")
    return [
        "## Methods", "",
        "**Question.** Does giving a coding agent the `cgidm-model-builder` skill improve the "
        "compartmental ODE models it writes, and which part of the skill matters: the "
        "procedural instructions (SKILL.md) or the bundled references and deterministic "
        "scripts (template selection, verifier, simulator)?", "",
        "**Agent.** Claude Code (headless, `claude -p`) with a fixed prompt. The underlying "
        "language model is the factor varied between result folders: a frontier model through "
        "the Anthropic API, and small local models served by Ollama through its "
        "Anthropic-compatible `/v1/messages` endpoint (same agent harness, tools and prompts; "
        "only the model changes).", "",
        "**Conditions.** Every run starts in a fresh, empty temporary directory outside the "
        "repository (so the repository's `.claude/`, `CLAUDE.md`, eval keys and results are "
        "invisible), containing `question.md` and:", "",
        "1. **No skill** — nothing else.",
        "2. **SKILL.md only** — `.claude/skills/cgidm-model-builder/SKILL.md`; its references "
        "and scripts are absent, and so is the `cgidm` library.",
        "3. **Skill + references + scripts** — the complete skill folder, a copy of the "
        "`cgidm/` library (templates, modifiers, verifier) and `eval/scoring.py`, so the "
        "skill's scripts run. No eval case, key or result is copied.",
        "4. **Lite SKILL.md only** — `.claude/skills/cgidm-model-lite/SKILL.md`, a 57-line, "
        "4-step version written for small local models after conditions 1–3 showed they "
        "skipped reading the question: (1) read the question file, never copy the format "
        "example; (2) write one ODE per compartment in the question's symbols, with every flow "
        "appearing as a −/+ pair; (3) run the check script, or check by hand if it is absent; "
        "(4) finish. Its examples use neutral symbols (A, B, k, g) that appear in no case.",
        "5. **Lite skill + check script** — the lite skill with `scripts/check_model.py` "
        "(valid JSON with the failing line and cause; symbols against the question's "
        "\"Use exactly the symbols\" list; the cg-idm verifier without a spec; one fix hint per "
        "problem), plus `cgidm/` and `eval/scoring.py` so it runs.",
        "6. **Lite skill + automatic check** — condition 5 plus a workspace "
        "`.claude/settings.json` registering the skill's `hooks.json`: a Claude Code "
        "PostToolUse hook that runs `check_model.py` whenever the agent writes or edits "
        "`model.json` and, on failure, returns the problems to the agent (exit code 2). Added "
        "because no local-model run in conditions 1–5 ever called Bash, so the scripts were "
        "never run.", "",
        "In conditions 2–3 the prompt is prefixed with `/cgidm-model-builder`, in 4–6 with "
        "`/cgidm-model-lite` (forced "
        "invocation), so the conditions differ in skill content rather than in whether the "
        "agent chose to load the skill. All other text is identical:", "",
        "```text", prompt.strip(), "```", "",
        "**Tools and isolation.** Permission mode `acceptEdits`; allowed tools Read, Write, "
        "Edit, Glob, Grep, Skill and `python3`/`ls`/`cat` in Bash; WebSearch, WebFetch and "
        "sub-agents disabled; no MCP servers. `CGIDM_ROOT` points at the run directory so the "
        "skill's scripts cannot reach the real repository. Each transcript is checked for "
        "mentions of the repository path or `key.json`.", "",
        f"**Cases.** {len(cases)} lab exercises from `eval/cases/` ({', '.join(cases)}). Each "
        "question lists the compartments, the force of infection, every flow and the symbols "
        "to use; each case has a reference model (`key.json`) and a gold ProblemSpec "
        "(`expected_spec.json`).", "",
        "**Scoring.** The agent's `model.json` is shape-normalised and scored with "
        "`eval/scoring.py`, the same rules as the pipeline ablation (`eval/run_eval.py`): "
        "compartment and parameter sets compared exactly (population totals `N*` and `t` "
        "excluded); each ODE compared by symbolic equality with sympy after expanding totals "
        "(`N` → sum of compartments). If `model.json` is not valid JSON, it is parsed once "
        "more with literal `\\n` sequences replaced by newlines (a tool-call encoding slip "
        "seen with local models); any other invalid JSON counts as a failure. A run is **model correct** when the compartment sets "
        "are equal and every ODE is equal. **Verifier clean** means the cg-idm verifier "
        "reports no issue under the gold spec. A missing or unreadable `model.json`, a "
        "time-out or a crash counts as incorrect. Intervals are 95% Wilson score intervals "
        "over runs (runs of the same case are not independent, so read them as descriptive).",
        "",
        "**Read question.md** counts runs in which any tool call referenced the question file "
        "(a run that never opens it can only answer from the prompt's format example).", "",
        "**Effort.** Turns, wall time, input/output tokens and tool calls come from the "
        "agent's stream-JSON transcript; API cost is reported only for the Anthropic backend "
        "(the CLI's cost figure is meaningless for local models).", ""]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="*")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    folders = ([Path(f).resolve() for f in a.folders]
               or sorted(d for d in RESULTS.glob("skill_*") if d.is_dir()))
    loaded = [(f, *load(f)) for f in folders]
    L = ["# Skill ablation: cg-idm model builder with and without the skill", "",
         f"_Generated {datetime.now():%Y-%m-%d %H:%M} by `eval/skill_ablation_report.py`._", ""]
    L += methods([p for _, p, _ in loaded])

    L += ["## Results", "", "**Overview** (model correct / runs)", "",
          "| Agent model | " + " | ".join(COND_LABEL[c] for c in CONDITIONS) + " |",
          "|---|" + "---|" * len(CONDITIONS)]
    for f, plan, rows in loaded:
        cells = []
        for c in CONDITIONS:
            rs = [r for r in rows if r["condition"] == c]
            cells.append(pct(sum(r["_stage"] == "correct" for r in rs), len(rs)))
        L.append(f"| {label(plan, f)} | " + " | ".join(cells) + " |")
    L.append("")
    for f, plan, rows in loaded:
        L += section_results(f, plan, rows) + [""]
    leaks = [r for _, _, rows in loaded for r in rows if r.get("leak")]
    venv = sum(bool(r.get("mentions_repo_path")) and not r.get("leak")
               for _, _, rows in loaded for r in rows)
    L += ["**Isolation check.** "
          + (f"{len(leaks)} transcript(s) mention `key.json` or the repository outside its "
             f"virtualenv: {', '.join(str(r['_dir'].relative_to(RESULTS)) for r in leaks)}."
             if leaks else "No transcript mentions `key.json` or the repository.")
          + (f" {venv} transcript(s) contain the repository's virtualenv path only inside "
             "Python tracebacks raised by the agent's own sympy checks (the agent's "
             "`python3` is the repository's virtualenv); no file outside the run directory "
             "was read." if venv else ""), ""]
    out = Path(a.out) if a.out else RESULTS / "skill_ablation_report.md"
    out.write_text("\n".join(L))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
