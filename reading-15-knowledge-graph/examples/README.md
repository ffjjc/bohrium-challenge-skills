# SciGraph-Pro 最小调用示例

本示例为**示意**，输入与输出均为合成数据，不冒充正式案例结果。

## 1. 输入（最小）

`/input/case.json`：
```json
{"case_id": "demo-001"}
```

`/input/corpus-manifest.json`：
```json
{"papers": [
  {"source_id": "primary", "doi": "10.0/demo.1", "title": "Demo paper A", "authors": ["A"], "license": "CC-BY-4.0"},
  {"source_id": "secondary", "doi": "10.0/demo.2", "title": "Demo paper B", "authors": ["B"], "license": "CC-BY-4.0"}
]}
```

`/input/primary-material.json`：
```json
{"paragraphs": [{"paragraph_id": "p1", "section": "methods", "text": "The catalyst was prepared by a hydrothermal method."}]}
```

`/input/secondary-material.json`：
```json
{"paragraphs": [{"paragraph_id": "s1", "section": "methods", "text": "The sample was synthesized by a hydrothermal method."}]}
```

## 2. 调用（按 SKILL.md 工作流）

```bash
SK=/skills/weekly-skill
python $SK/scripts/parse_input.py --input /input --work /app/work
# Agent 按 $SK/prompts/extract_entities.md 与 extract_relations.md 产出 entities.json/relations.json
python $SK/scripts/verify_evidence.py --work /app/work
python $SK/scripts/align.py --work /app/work
python $SK/scripts/detect_conflict.py --work /app/work
python $SK/scripts/validate.py --work /app/work
python $SK/scripts/query.py --work /app/work --query-file /app/work/queries.json
python $SK/scripts/export.py --work /app/work --out /app/output
python $SK/scripts/assemble.py --work /app/work --out /app/output
```

## 3. 示意输出（result.json 节选，标注为示例）

```json
{
  "case_id": "demo-001",
  "status": "success",
  "status_reason": "completed: 4 nodes, 2 relations, 3 queries",
  "graph": {
    "nodes": [
      {"id": "n1", "entity_type": "method", "canonical_name": "hydrothermal method",
       "sources": [{"source_id": "primary", "paragraph_id": "p1",
                    "quote": "prepared by a hydrothermal method", "attribution": "author_asserted"}]},
      {"id": "n2", "entity_type": "method", "canonical_name": "hydrothermal method",
       "sources": [{"source_id": "secondary", "paragraph_id": "s1",
                    "quote": "synthesized by a hydrothermal method", "attribution": "author_asserted"}]}
    ],
    "edges": []
  },
  "alignments": [
    {"canonical_id": "n1", "decision": "merged", "members": ["n1", "n2"],
     "basis": {"rationale": "type=method alias=True ctx=0.50 nb=0.00"}}
  ],
  "queries": [],
  "uncertainty": [],
  "change_records": [{"step": "evidence_verification", "note": "checked=2 hit=2 miss=0"}],
  "evidence": {"verified": 2, "miss": 0, "total": 2}
}
```

说明：`queries` 为空仅因本示例输入最小；正式执行按 SKILL.md 要求至少产出 3 个查询。
