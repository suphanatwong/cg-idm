#!/usr/bin/env python3
"""List the template catalogue: id, compartments, non-default facets, accepted modifiers.

Usage:
  list_templates.py                         # every selectable template
  list_templates.py --source basic          # one source folder (basic, keeling_rohani)
  list_templates.py --where transmission_route=vector --where demography=births_deaths
  list_templates.py --show basic/sir        # full JSON of one template (ODEs included)
  list_templates.py --facets                # the ontology vocabulary (facets, values, weights)
  list_templates.py --modifiers             # the modifier registry (requires / effects)
"""
from __future__ import annotations

import argparse
import json

import _repo  # noqa: F401  (puts cgidm on sys.path)
from cgidm.catalog import candidates, load_catalog
from cgidm.modifiers import MODIFIERS
from cgidm.ontology import FACETS


def _val(s: str):
    return {"true": True, "false": False}.get(s.lower(), s)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source")
    ap.add_argument("--where", action="append", default=[], metavar="FACET=VALUE")
    ap.add_argument("--show")
    ap.add_argument("--facets", action="store_true")
    ap.add_argument("--modifiers", action="store_true")
    ap.add_argument("--all", action="store_true", help="include aliases (equivalent_to)")
    a = ap.parse_args()

    if a.facets:
        for n, f in FACETS.items():
            print(f"{n:22} w={f['weight']} default={f['default']!r} values={f['values']}")
        return
    if a.modifiers:
        for n, m in MODIFIERS.items():
            print(f"{n:20} requires={m['requires']} effects={m['effects']}\n"
                  f"{'':20} {m['description']}")
        return
    cat = load_catalog()
    if a.show:
        t = cat.get(a.show) or cat.get(f"basic/{a.show}") or cat.get(f"keeling_rohani/{a.show}")
        if not t:
            raise SystemExit(f"no template {a.show!r}")
        print(json.dumps(t, indent=2))
        return
    pool = cat if a.all else candidates()
    conds = [w.split("=", 1) for w in a.where]
    for tid, t in sorted(pool.items()):
        if a.source and t["source"] != a.source:
            continue
        feats = t["features"]
        if any((_val(v) not in feats[k]) if isinstance(feats[k], list) else feats[k] != _val(v)
               for k, v in conds):
            continue
        nondefault = {k: v for k, v in feats.items() if v != FACETS[k]["default"]}
        alias = f"  = {t['equivalent_to']['template']}+{t['equivalent_to']['modifiers']}" \
            if "equivalent_to" in t else ""
        print(f"{tid:28} {t.get('compartments', [])}  {nondefault}{alias}")
        print(f"{'':28} {t.get('name', '')}: {t.get('description', '')[:110]}")


if __name__ == "__main__":
    main()
