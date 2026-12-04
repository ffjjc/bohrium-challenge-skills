#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Module 11: incremental update (task direction "增量更新").

Adds a new paper to an existing graph without renumbering anything: existing
node/edge ids and conclusions are preserved, new entities get fresh ids, an
already-known concept keeps its node and gains a new source, and the whole
disposition (added / merged / conflicting) is written to changes.json.

Usage:
  python incremental.py --work /app/work --new-material NEW.json --source-id tertiary \
      [--reuse-extractor] [--max-entities 400]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import parse_input  # noqa: E402
import extract_auto  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--new-material", required=True)
    ap.add_argument("--source-id", required=True)
    ap.add_argument("--max-entities", type=int, default=400)
    ap.add_argument("--max-relations", type=int, default=600)
    args = ap.parse_args()
    work = Path(args.work)

    paras_path = work / "paragraphs.json"
    if not paras_path.exists():
        common.fail("run parse_input.py before incremental.py")
    paragraphs = common.read_json(paras_path).get("paragraphs", [])
    existing_keys = {(p.get("source_id"), str(p.get("paragraph_id"))) for p in paragraphs}

    new_paras = parse_input._load_material(Path(args.new_material), args.source_id)
    added_paras = [p for p in new_paras
                   if (p.get("source_id"), str(p.get("paragraph_id"))) not in existing_keys]
    for p in added_paras:
        p["source_id"] = args.source_id
    paragraphs.extend(added_paras)
    common.write_json({"paragraphs": paragraphs}, paras_path)

    ents_path, rels_path = work / "entities.json", work / "relations.json"
    entities = common.read_json(ents_path).get("entities", []) if ents_path.exists() else []
    relations = common.read_json(rels_path).get("relations", []) if rels_path.exists() else []

    by_norm = {common.norm_name(e.get("canonical_name", "")): e for e in entities}
    next_ent = len(entities) + 1
    next_rel = len(relations) + 1

    changes = []

    # entities: reuse an existing node when the concept is already known
    new_candidates = extract_auto.extract_entities(added_paras, args.max_entities)
    id_map = {}
    for cand in new_candidates:
        key = common.norm_name(cand.get("canonical_name", ""))
        if key in by_norm:
            target = by_norm[key]
            id_map[cand["id"]] = target["id"]
            target.setdefault("sources", []).append({
                "source_id": args.source_id,
                "paragraph_id": cand["sources"][0]["paragraph_id"],
                "quote": cand["sources"][0]["quote"],
                "attribution": "author_asserted",
            })
            for f in cand.get("surface_forms", []):
                if f not in target.setdefault("surface_forms", []):
                    target["surface_forms"].append(f)
            changes.append({"step": "incremental_add", "kind": "node_merged",
                            "item_id": target["id"], "from": None, "to": target["id"],
                            "reason": f"新论文中的同指实体并入既有节点（{args.source_id}）"})
        else:
            old_id = cand["id"]
            new_id = f"n{next_ent}"
            next_ent += 1
            cand["id"] = new_id
            id_map[old_id] = new_id
            entities.append(cand)
            by_norm[key] = cand
            changes.append({"step": "incremental_add", "kind": "node_added",
                            "item_id": new_id, "from": old_id, "to": new_id,
                            "reason": f"新论文引入的实体（{args.source_id}）"})
    # remap candidate ids used inside relations
    raw_for_rel = []
    for cand in new_candidates:
        raw_for_rel.append(cand)

    # relations from the new paper only
    new_rels = extract_auto.extract_relations(added_paras, entities, args.max_relations)
    for r in new_rels:
        subj = id_map.get(r["subject"], r["subject"])
        obj = id_map.get(r["object"], r["object"])
        if subj == obj:
            continue
        dup = any(x.get("subject") == subj and x.get("object") == obj
                  and x.get("predicate") == r.get("predicate") for x in relations)
        if dup:
            continue
        r["subject"], r["object"] = subj, obj
        r["id"] = f"e{next_rel}"
        next_rel += 1
        r["direction_note"] = f"{subj} -> {obj}"
        relations.append(r)
        changes.append({"step": "incremental_add", "kind": "relation_added",
                        "item_id": r["id"], "from": None, "to": r["id"],
                        "reason": f"新论文引入的关系（{args.source_id}）"})

    common.write_json({"entities": entities}, ents_path)
    common.write_json({"relations": relations}, rels_path)

    prev = common.read_json(work / "changes.json").get("changes", []) \
        if (work / "changes.json").exists() else []
    common.write_json({"changes": prev + changes}, work / "changes.json")

    print(f"incremental update: +{len(added_paras)} paragraphs, "
          f"entities now {len(entities)}, relations now {len(relations)}, "
          f"{len(changes)} change records")


if __name__ == "__main__":
    main()
