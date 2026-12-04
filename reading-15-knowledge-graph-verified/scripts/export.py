#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 9/11: graph export (GraphML + JSON-LD) and optional visualization.

GraphML and JSON-LD are emitted as plain UTF-8 text with no third-party
library. A matplotlib PNG/SVG is produced only when matplotlib is available;
its absence never blocks the machine-readable outputs.

Usage:
  python export.py --work /app/work --out /app/output
"""
import argparse
import sys
from pathlib import Path
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def graphml(entities, rels):
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
             '<key id="label" for="node" attr.name="label" attr.type="string"/>',
             '<key id="type" for="node" attr.name="entity_type" attr.type="string"/>',
             '<key id="src" for="node" attr.name="sources" attr.type="string"/>',
             '<key id="pred" for="edge" attr.name="predicate" attr.type="string"/>',
             '<key id="evid" for="edge" attr.name="evidence" attr.type="string"/>',
             '<graph id="scigraph" edgedefault="directed">']
    for e in entities:
        srcs = "; ".join(f"{s.get('source_id')}:{s.get('paragraph_id')}" for s in e.get("sources", []))
        label = escape(str(e.get("canonical_name", e.get("id", ""))))
        lines.append(f'  <node id="{escape(str(e["id"]))}">'
                     f'<data key="label">{label}</data>'
                     f'<data key="type">{escape(str(e.get("entity_type","")))}</data>'
                     f'<data key="src">{escape(srcs)}</data></node>')
    for r in rels:
        ev = "; ".join(f"{x.get('source_id')}:{x.get('paragraph_id')}" for x in r.get("evidence", []))
        q = r.get("qualifiers") or {}
        extra = ""
        if q.get("value") not in (None, ""):
            extra = f" [{q.get('value')}{q.get('unit','')}]"
        lines.append(f'  <edge id="{escape(str(r.get("id")))}" '
                     f'source="{escape(str(r.get("subject")))}" target="{escape(str(r.get("object")))}">'
                     f'<data key="pred">{escape(str(r.get("predicate")) + extra)}</data>'
                     f'<data key="evid">{escape(ev)}</data></edge>')
    lines.append("</graph></graphml>")
    return "\n".join(lines)


def jsonld(entities, rels):
    ctx = {
        "@context": {
            "sgp": "https://example.org/scigraph-pro/ns#",
            "prov": "http://www.w3.org/ns/prov#",
            "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
            "label": "rdfs:label", "type": "sgp:entityType",
            "predicate": "sgp:predicate", "wasDerivedFrom": {"@id": "prov:wasDerivedFrom", "@type": "@id"},
        }
    }
    graph = []
    for e in entities:
        node = {"@id": "sgp:" + str(e["id"]), "@type": "sgp:Entity",
                "label": e.get("canonical_name"), "type": e.get("entity_type"),
                "wasDerivedFrom": [f"sgp:{s.get('source_id')}/{s.get('paragraph_id')}"
                                   for s in e.get("sources", [])]}
        graph.append(node)
    for r in rels:
        edge = {"@id": "sgp:" + str(r.get("id")), "@type": "sgp:Relation",
                "sgp:subject": {"@id": "sgp:" + str(r.get("subject"))},
                "sgp:object": {"@id": "sgp:" + str(r.get("object"))},
                "predicate": r.get("predicate"),
                "wasDerivedFrom": [f"sgp:{x.get('source_id')}/{x.get('paragraph_id')}"
                                   for x in r.get("evidence", [])]}
        graph.append(edge)
    import json as _json
    return _json.dumps({"@context": ctx["@context"], "@graph": graph}, ensure_ascii=False, indent=2)


def visualize(entities, rels, out_path):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return False
    fig, ax = plt.subplots(figsize=(10, 7))
    ids = [e["id"] for e in entities]
    # simple layered layout: primary left, secondary right, others middle
    x = {}
    for e in entities:
        src = {s.get("source_id") for s in e.get("sources", [])}
        x[e["id"]] = -1.0 if src == {"primary"} else (1.0 if src == {"secondary"} else 0.0)
    import math
    n = len(ids)
    pos = {eid: (x[eid] + 0.12 * (i % 5), 10 - 2.0 * (i % 6) + 0.4 * (i // 6))
           for i, eid in enumerate(ids)}
    type_colors = {}
    palette = ["#4C72B0", "#DD8452", "#55A868", "#C44E52", "#8172B2", "#CCB974",
               "#64B5CD", "#8C8C8C", "#A1C9F4", "#FFB482", "#B9C0C0", "#9A607F", "#6D904F"]
    for e in entities:
        c = palette[hash(e.get("entity_type", "")) % len(palette)]
        type_colors[e.get("entity_type")] = c
        ax.scatter(*pos[e["id"]], s=220, c=c, zorder=3)
        ax.annotate(e.get("canonical_name", "")[:28], pos[e["id"]], fontsize=7, ha="center", zorder=4)
    for r in rels:
        a, b = pos[r.get("subject")], pos[r.get("object")]
        ax.annotate("", xy=b, xytext=a,
                    arrowprops=dict(arrowstyle="-|>", color="gray", lw=0.8, alpha=0.7))
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        ax.text(mx, my, r.get("predicate", ""), fontsize=5.5, color="black", alpha=0.8)
    ax.set_title("SciGraph-Pro graph (visualization only; machine-readable result is authoritative)")
    ax.axis("off")
    fig.tight_layout()
    fig.savefig(out_path, dpi=160)
    plt.close(fig)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    work = Path(args.work)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    entities = common.read_json(work / "entities.json").get("entities", [])
    rels = common.read_json(work / "relations.json").get("relations", [])

    (out / "graph.graphml").write_text(graphml(entities, rels), encoding="utf-8")
    (out / "graph.jsonld").write_text(jsonld(entities, rels), encoding="utf-8")
    try:
        made_png = visualize(entities, rels, out / "graph.png")
    except Exception as exc:  # visualisation is optional; never fail the export
        print(f"warning: graph.png skipped ({type(exc).__name__}: {exc})")
        made_png = False
    print(f"exported graph.graphml + graph.jsonld to {out}; png={made_png}")


if __name__ == "__main__":
    main()
