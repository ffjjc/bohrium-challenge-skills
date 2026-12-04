# SciGraph-Pro 最小调用示例

> 本示例为**示意**：输入与输出均为合成数据，用于说明接口与完整使用流程，**不冒充正式案例结果**。

## 1 输入（最小）

`/input/case.json`
```json
{"case_id": "demo-001",
 "output_contract": ["case_id", "status", "graph", "evidence"]}
```

`/input/corpus-manifest.json`
```json
{"papers": [
  {"source_id": "primary", "doi": "10.0/demo.1", "title": "Demo paper A",
   "authors": ["A"], "license": "CC-BY-4.0"},
  {"source_id": "secondary", "doi": "10.0/demo.2", "title": "Demo paper B",
   "authors": ["B"], "license": "CC-BY-4.0"}
]}
```

`/input/primary-material.json`
```json
{"paragraphs": [
  {"paragraph_id": "p1", "section": "methods",
   "text": "Anatase TiO2 was prepared by a hydrothermal method at 180 C for 12 h."},
  {"paragraph_id": "p2", "section": "results",
   "text": "The photocatalyst achieved a hydrogen evolution rate of 1200 umol g-1 h-1 under a 300 W Xe lamp, outperforming the Degussa P25 benchmark."}
]}
```

`/input/secondary-material.json`
```json
{"paragraphs": [
  {"paragraph_id": "s1", "section": "results",
   "text": "The MoS2 nanosheets achieved 850 umol g-1 h-1, higher than the P25 TiO2 reference."}
]}
```

## 2 调用

```bash
SK=/skills/weekly-skill
python $SK/scripts/parse_input.py     --input /input --work /app/work
python $SK/scripts/extract_auto.py    --work /app/work
python $SK/scripts/verify_evidence.py --work /app/work
python $SK/scripts/qualify.py         --work /app/work
# 可选：按 $SK/prompts/extract_entities.md 与 extract_relations.md 精修后重跑上面两步
python $SK/scripts/align.py           --work /app/work
python $SK/scripts/detect_conflict.py --work /app/work
python $SK/scripts/validate.py        --work /app/work
python $SK/scripts/propose_queries.py --work /app/work
python $SK/scripts/query.py           --work /app/work --query-file /app/work/queries.json
python $SK/scripts/export.py          --work /app/work --out /app/output
python $SK/scripts/assemble.py        --work /app/work --out /app/output
python $SK/scripts/metrics.py         --work /app/work --out /app/output/metrics.json
python $SK/scripts/report.py          --work /app/work --out /app/output
```

## 3 示意输出（`result.json` 节选，标注为示例）

```json
{
  "case_id": "demo-001",
  "status": "success",
  "status_reason": "completed: 12 nodes, 6 relations, 5 queries",
  "graph": {
    "nodes": [
      {"id": "n1", "entity_type": "material", "canonical_name": "anatase TiO2",
       "surface_forms": ["anatase TiO2"],
       "sources": [{"source_id": "primary", "paragraph_id": "p1",
                    "quote": "Anatase TiO2 was prepared by a hydrothermal method",
                    "attribution": "author_asserted"}]}
    ],
    "edges": [
      {"id": "e1", "subject": "n5", "predicate": "outperforms", "object": "n7",
       "evidence": [{"source_id": "primary", "paragraph_id": "p2",
                     "quote": "achieved a hydrogen evolution rate of 1200 umol g-1 h-1 under a 300 W Xe lamp, outperforming the Degussa P25 benchmark"}],
       "qualifiers": {"metric": "hydrogen evolution rate", "value": 1200,
                      "unit": "umol g-1 h-1",
                      "condition": [{"variable": "light source", "value": "300", "unit": "W"}],
                      "comparison_target": "Degussa P25 benchmark",
                      "negation": false, "modality": "reported",
                      "statistical_type": "comparative", "significance": null,
                      "evidence_strength": "direct"}}
    ]
  },
  "alignments": [
    {"canonical_id": "n1", "decision": "merged", "members": ["n1", "n9"],
     "basis": {"rationale": "type=material exact=True alias=True ctx=0.42 nb=0.31"},
     "confidence": 0.42}
  ],
  "conflicts": [
    {"id": "x1", "kind": "missing_condition", "involved": ["e6"],
     "resolution": "review",
     "evidence": [{"note": "quantified relation without a reported condition"}]}
  ],
  "queries": [
    {"id": "q3", "natural_language": "Pt/anatase TiO2 相对 Degussa P25 的产氢速率是多少？在什么条件下？",
     "type": "quantified",
     "result": {"found": true, "relations": ["e1"]},
     "evidence": [{"relation_id": "e1", "source_id": "primary", "paragraph_id": "p2",
                   "quote": "achieved a hydrogen evolution rate of 1200 umol g-1 h-1"}]}
  ],
  "uncertainty": [{"kind": "qualifier_unreported", "item": {"relation_id": "e6", "field": "condition"}}],
  "change_records": [{"step": "evidence_verification", "note": "checked=41 hit=41 miss=0"}],
  "evidence": {"verified": 41, "miss": 0, "total": 41, "unverified": []}
}
```

说明：`queries` 在示例中仅列 1 条以节省篇幅；正式执行按 SKILL.md 要求产出 ≥3 个并全部实际运行。
