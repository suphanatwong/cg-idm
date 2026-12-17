#!/usr/bin/env python3
"""One check for a compartmental ODE model written as model.json.

  1. the file is valid JSON (reports the line and the usual cause when it is not)
  2. its shape is {compartments, parameters, ode: {dX: expr}}
  3. the symbols match the ones the question lists ("Use exactly the symbols ...")
  4. the rule-based verifier (cgidm.verify): one ODE per compartment, declared symbols,
     a transmission term, balanced flows

Usage:  check_model.py model.json [--question question.md]
Prints PASS and exits 0, or prints numbered problems, each with how to fix it, and exits 1.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import _repo  # noqa: F401  (puts the repo and eval/ on sys.path)
from scoring import normalize_output  # eval/scoring.py
from cgidm.schema import ModelSpec
from cgidm.verify import _IDENT, _TOTAL, verify

HINTS = [
    ("Missing ODE for", "add one ODE \"dX\" for each listed compartment X"),
    ("ODE for undeclared", "add X to \"compartments\", or fix the spelling of dX"),
    ("ODE parse error", "use plain sympy: 2*S not 2S, ** or ^ for powers, Heaviside(t - 7)"),
    ("Unknown functions", "only exp, log, sqrt, Heaviside, Min, Max are allowed; write k*(1 - e), "
                          "not k(1 - e)"),
    ("Undeclared symbols", "add each symbol to \"parameters\" with a description"),
    ("Declared parameters not used", "remove these parameters, or use them where the question "
                                     "says"),
    ("No transmission term", "the infection term must multiply two compartments, "
                             "e.g. rate*S*I/N"),
    ("Flows not balanced", "every flow leaves one compartment and enters another: a term with "
                           "- in one ODE needs the same term with + in its target ODE. The "
                           "residual is the flow that has no partner"),
]

SYMBOLS_LINE = re.compile(r"symbols?\s*:?\s*(.+?)(?:\.\s|\.$|\n)", re.I | re.S)


def question_symbols(text: str) -> set[str]:
    """Symbols from a sentence such as 'Use exactly the symbols S, I, R, beta.'"""
    out: set[str] = set()
    for m in SYMBOLS_LINE.finditer(text):
        if "exactly" in text[max(0, m.start() - 40):m.start()].lower() or "use" in \
                text[max(0, m.start() - 40):m.start()].lower():
            out |= {s for s in re.split(r"[,\s]+|\band\b", m.group(1)) if _IDENT.fullmatch(s)}
    return out - {"and", "the", "only"}


def house_roles() -> dict[str, str]:
    """Role of each symbol in the library's own notation (cgidm/templates/basic): 'contact'
    (contact or biting rate), 'prob' (transmission probability per contact) or 'rate' (a
    per-capita rate of leaving one compartment: recovery, waning, progression)."""
    import _repo as R
    roles: dict[str, str] = {}
    for f in sorted((R.ROOT / "cgidm" / "templates" / "basic").glob("*.json")):
        d = json.loads(f.read_text())
        for k, v in (d.get("parameters") or d.get("model", {}).get("parameters") or {}).items():
            v = v.lower()
            role = ("prob" if "probability" in v else
                    "contact" if "contact rate" in v or "biting rate" in v else
                    "rate" if any(w in v for w in ("recovery", "waning", "progression")) else "")
            if role and roles.setdefault(k, role) != role:
                roles[k] = ""          # used two ways: no rule
    return {k: r for k, r in roles.items() if r}


def role_of(sym: str, roles: dict[str, str]) -> str:
    """'c_m' -> role of 'c'; 'rho_w' -> role of 'rho'."""
    if sym in roles:
        return roles[sym]
    return roles.get(sym.split("_")[0], "")


def role_problems(m: ModelSpec, want: set[str]) -> list[str]:
    """Symbols used in the wrong kind of term, judged by the library's notation. Applied only
    when the question lists both a contact-rate and a probability symbol in that notation."""
    import sympy as sp
    roles = house_roles()
    qroles = {s: role_of(s, roles) for s in want}
    probs = sorted(s for s, r in qroles.items() if r == "prob")
    if not probs or not any(r == "contact" for r in qroles.values()):
        return []
    comps = set(m.compartments)
    out: list[str] = []
    seen: set[tuple] = set()
    for lhs, expr in m.ode.items():
        names = set(_IDENT.findall(expr))
        loc = {n: sp.Symbol(n) for n in names}
        try:
            e = sp.expand(sp.parse_expr(expr, local_dict=loc))
        except Exception:
            continue
        for term in sp.Add.make_args(e):
            syms = {str(x) for x in term.free_symbols}
            ncomp = len(syms & comps)
            params = syms - comps - {"t"}
            tstr = str(-term if term.could_extract_minus_sign() else term)
            if ncomp == 1:
                for p in sorted(params):
                    if qroles.get(p, role_of(p, roles)) == "prob" and (p, "lin") not in seen:
                        seen.add((p, "lin"))
                        out.append(f"{p} is a transmission probability per contact (usual "
                                   f"notation), but in {lhs} it is a rate out of one compartment: "
                                   f"{tstr}. fix: a probability only multiplies the contact rate "
                                   f"in an infection term, e.g. c*rho*S*I/N. Recovery (I -> S or "
                                   f"I -> R) uses the recovery rate, e.g. nu*I")
            elif ncomp >= 2:
                kinds = {role_of(p, roles) for p in params}
                if "contact" in kinds and "prob" not in kinds and (tstr, "noprob") not in seen:
                    seen.add((tstr, "noprob"))
                    out.append(f"the infection term {tstr} has a contact rate but no "
                               f"transmission probability. fix: multiply it by the probability "
                               f"({', '.join(probs)}), e.g. c*rho*S*I/N; every infection term is "
                               f"contact rate * probability * S * I / N")
                for p in sorted(params):
                    if role_of(p, roles) == "rate" and (p, "inf") not in seen:
                        seen.add((p, "inf"))
                        out.append(f"{p} is a recovery-type rate (usual notation), but in {lhs} "
                                   f"it is in the infection term {tstr}. fix: infection uses "
                                   f"contact rate * transmission probability; {p} belongs in a "
                                   f"term with one compartment, e.g. {p}*I")
    return out


def load(path: Path) -> dict | None:
    text = path.read_text()
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        line = text.splitlines()[e.lineno - 1] if e.lineno <= len(text.splitlines()) else ""
        print(f"1. INVALID JSON at line {e.lineno}, column {e.colno}: {e.msg}")
        print(f"   line: {line.strip()[:120]}")
        if "\\n" in text:
            print("   fix: the file contains the two characters \\n; write real line breaks "
                  "(or none) instead")
        print("   fix: check for a missing comma between items, or a missing } or ]")
        return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--question", help="question file, to compare symbols (default: "
                                       "question.md next to the model, if present)")
    a = ap.parse_args()
    mpath = Path(a.model)
    if not mpath.exists():
        sys.exit(f"{mpath} not found: write the model there first")
    raw = load(mpath)
    if raw is None:
        sys.exit(1)

    numeric = []
    if isinstance(raw, dict) and isinstance(raw.get("parameters"), dict):
        for k, v in raw["parameters"].items():
            if not isinstance(v, str):
                numeric.append(k)
                raw["parameters"][k] = str(v)
    d, fixes = normalize_output(raw)
    problems: list[str] = []
    if numeric:
        problems.append(f"parameters {numeric} have a number as their value. fix: each "
                        "parameter's value is a short text description; write numbers such "
                        "as a start time directly in the ODEs, e.g. Heaviside(t - 30)")
    for f in fixes:
        problems.append(f"shape: {f}. fix: write exactly "
                        "{\"compartments\": [...], \"parameters\": {...}, "
                        "\"ode\": {\"dX\": \"...\"}}")
    if not d.get("ode"):
        print("1. NO ODEs found. fix: write {\"compartments\": [...], \"parameters\": {...}, "
              "\"ode\": {\"dX\": \"expr\", ...}}")
        sys.exit(1)

    m = ModelSpec.from_dict({"compartments": d.get("compartments") or [k[1:] for k in d["ode"]],
                             "parameters": d.get("parameters") or {},
                             "ode": d["ode"], "nonconserved": d.get("nonconserved", [])})

    qpath = Path(a.question) if a.question else mpath.parent / "question.md"
    if qpath.exists():
        want = question_symbols(qpath.read_text())
        if want:
            used = set(m.compartments) | set(m.parameters)
            for e in m.ode.values():
                used |= set(_IDENT.findall(e))
            used -= {"t", "exp", "log", "sqrt", "Heaviside", "Min", "Max", "Piecewise"}
            want.discard("t")
            missing = sorted(s for s in want - used if not _TOTAL.match(s))
            extra = sorted(s for s in used - want if not _TOTAL.match(s))
            if missing:
                problems.append(f"the question asks for symbols your model does not use: "
                                f"{missing}. fix: re-read {qpath.name} and use them")
            if extra:
                problems.append(f"your model uses symbols the question does not list: {extra}. "
                                f"fix: replace them with the question's symbols")
            problems += role_problems(m, want)
    elif a.question:
        print(f"note: {qpath} not found, symbols not compared")

    for issue in verify(m, None):
        hint = next((h for k, h in HINTS if issue.startswith(k)), "")
        problems.append(issue + (f". fix: {hint}" if hint else ""))

    if not problems:
        print("PASS: valid JSON, symbols match the question, verifier found no issues")
        return
    for i, p in enumerate(problems, 1):
        print(f"{i}. {p}")
    sys.exit(1)


if __name__ == "__main__":
    main()
