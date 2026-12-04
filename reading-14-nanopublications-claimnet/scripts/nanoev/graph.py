"""Claim network construction: entities, claim nodes, and typed edges.

The network is what makes cross-section audit possible: once two claims share a
normalised entity and a quantity, a disagreement between them becomes a computable
finding instead of a reviewer's memory test.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

from . import util

STOP = {"the", "a", "an", "of", "for", "and", "or", "with", "its", "their", "this", "these",
        "was", "were", "is", "are", "be", "been", "in", "on", "at", "to", "from", "by",
        "observed", "reported", "measured", "showed", "found", "value", "results",
        "same", "such", "both", "all", "each"}


def entity_key(label: str) -> str:
    """Normalise an entity label to a comparable key.

    Claims about the same object are worded differently ("the regenerated LiFePO4 cathode"
    vs "the pristine LiFePO4 cathode"). The head noun phrase — the last two content words —
    is what makes them comparable, while the full token list stays available for exact
    matching.
    """
    tokens = [t for t in re.findall(r"[A-Za-z0-9µμ°+./-]+", (label or "").lower())]
    kept = [t for t in tokens if t not in STOP and len(t) > 1]
    if not kept:
        return ""
    return " ".join(kept[-2:]) if len(kept) >= 2 else kept[-1]


def full_key(label: str) -> str:
    tokens = [t for t in re.findall(r"[A-Za-z0-9µμ°+./-]+", (label or "").lower())]
    return " ".join(t for t in tokens if t not in STOP and len(t) > 1)


def _claim_id(claim: dict, i: int) -> str:
    return claim.get("cid") or claim.get("id") or "C%02d" % i


def build(ledger: dict) -> dict:
    """Return {nodes, edges, entities, stats} for a claim set."""
    claims = ledger.get("claims") or []
    nodes: List[dict] = []
    entities: Dict[str, dict] = {}
    edges: List[dict] = []

    for i, claim in enumerate(claims, 1):
        cid = _claim_id(claim, i)
        subject = (claim.get("subject") or {}).get("label") or ""
        obj = (claim.get("object") or {}).get("label") or ""
        value = (claim.get("object") or {}).get("value")
        unit = (claim.get("object") or {}).get("unit")
        nodes.append({"id": cid, "type": "claim", "statement": claim.get("statement"),
                      "claim_type": claim.get("claim_type"), "section": _section(claim),
                      "value": value, "unit": unit,
                      "subject_key": entity_key(subject), "subject_full": full_key(subject),
                      "object_key": entity_key(obj), "object_full": full_key(obj)})
        for role, label in (("subject", subject), ("object", obj)):
            key = entity_key(label)
            if not key:
                continue
            node = entities.setdefault(key, {"id": "E:" + key, "type": "entity", "label": label,
                                             "claims": []})
            if cid not in node["claims"]:
                node["claims"].append(cid)
            edges.append({"from": cid, "to": node["id"], "type": role})

    # claim-claim edges: shared entity, then a semantic label
    by_entity: Dict[str, List[str]] = {k: v["claims"] for k, v in entities.items()}
    seen = set()
    for key, members in by_entity.items():
        for a_i in range(len(members)):
            for b_i in range(a_i + 1, len(members)):
                a, b = members[a_i], members[b_i]
                pair = tuple(sorted((a, b)))
                if pair in seen:
                    continue
                seen.add(pair)
                edge = _classify(a, b, key, {n["id"]: n for n in nodes})
                edges.append(edge)

    stats = {"claims": len(nodes), "entities": len(entities),
             "claim_edges": sum(1 for e in edges if e["from"].startswith("C") and e["to"].startswith("C")),
             "shared_entity_pairs": len(seen)}
    return {"nodes": nodes, "entities": list(entities.values()), "edges": edges, "stats": stats}


def _section(claim: dict) -> Optional[str]:
    ev = (claim.get("evidence") or [{}])[0]
    return (ev.get("locator") or {}).get("section")


VALUE_STOP = re.compile(r"\b(a|an|the|its|their)\b", re.I)


def _classify(a: str, b: str, entity: str, nodes: Dict[str, dict]) -> dict:
    na, nb = nodes.get(a, {}), nodes.get(b, {})
    va, vb = na.get("value"), nb.get("value")
    ua, ub = (na.get("unit") or "").lower(), (nb.get("unit") or "").lower()
    same_quantity = (bool(na.get("object_full")) and na.get("object_full") == nb.get("object_full")
                     and na.get("subject_full") == nb.get("subject_full"))
    if same_quantity and va is not None and vb is not None and ua and ua == ub:
        if va == vb:
            kind = "same_value"
        elif min(abs(va), abs(vb)) and max(abs(va), abs(vb)) / max(min(abs(va), abs(vb)), 1e-12) > 1.1:
            kind = "value_conflict"
        else:
            kind = "near_value"
    elif same_quantity:
        kind = "same_quantity"
    else:
        kind = "shares_entity"
    return {"from": a, "to": b, "type": kind, "entity": entity,
            "same_section": na.get("section") == nb.get("section")}
