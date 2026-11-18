"""Run all eval cases: parse + generate + verify, compare structure with key.
Usage: python3 eval/run_eval.py [case_name ...] [--gold-spec]"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

from cgidm.pipeline import generate
from cgidm.schema import ModelSpec, ProblemSpec
from cgidm.verify import verify

CASES = Path(__file__).parent / "cases"
OUT = Path(__file__).parent / "results" / datetime.now().strftime("%Y%m%d_%H%M%S")


def compare(gen: ModelSpec, key: ModelSpec) -> dict:
    gc, kc = set(gen.compartments), set(key.compartments)
    gp, kp = set(gen.parameters), set(key.parameters)
    return {"compartments_missing": sorted(kc - gc), "compartments_extra": sorted(gc - kc),
            "params_missing": sorted(kp - gp), "params_extra": sorted(gp - kp)}


def main(argv: list[str]) -> None:
    gold = "--gold-spec" in argv
    names = [a for a in argv if not a.startswith("--")]
    OUT.mkdir(parents=True, exist_ok=True)
    for case in sorted(CASES.iterdir()):
        if names and case.name not in names:
            continue
        print(f"\n== {case.name} ==")
        key = ModelSpec.from_dict(json.loads((case / "key.json").read_text()))
        spec = ProblemSpec.from_dict(json.loads((case / "expected_spec.json").read_text())) if gold else None
        model, spec, issues = generate((case / "question.md").read_text(), spec=spec)
        result = {"case": case.name, "spec": spec.to_dict(), "model": model.to_dict(),
                  "issues": issues, "vs_key": compare(model, key),
                  "key_issues": verify(key, spec)}
        (OUT / f"{case.name}.json").write_text(json.dumps(result, indent=2))
        print(json.dumps(result, indent=2))
    print(f"\nResults -> {OUT}")


if __name__ == "__main__":
    main(sys.argv[1:])
