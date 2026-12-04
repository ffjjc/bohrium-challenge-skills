# 关系抽取指令（模块5/6）

基于 `/app/work/entities.json` 与 `/app/work/paragraphs.json`，抽取有证据支持的关系，写入 `/app/work/relations.json`。

## 输出格式

```json
{"relations": [
  {"id": "e1", "subject": "n1", "predicate": "uses", "object": "n2",
   "evidence": [{"source_id": "primary", "paragraph_id": "p4", "quote": "TiO2 was used for hydrogen evolution"}],
   "qualifiers": {"metric": "", "value": null, "unit": "", "condition": [],
                  "comparison_target": "", "negation": false, "modality": "reported",
                  "statistical_type": null, "significance": null, "evidence_strength": "direct"},
   "confidence": 0.9, "direction_note": "TiO2 -> hydrogen evolution"}
]}
```

- `predicate` 取值见 `schema.md`：uses/part_of/is_a/proposes/compares/outperforms/reduces/affects/validates/depends_on/supports/contradicts/evaluates/reports/correlates。
- `subject`/`object` 必须引用 `entities.json` 中的实体 id；方向按 `schema.md` 的方向语义。
- `evidence[].quote` 为**原文逐字证据**，须支持该关系成立（不只是两个实体同现）。

## 限定槽（qualifiers，模块6/创新B）

- `condition`：`[{"variable":"light source","value":"300 W Xe","unit":""}, ...]`。
- `metric/value/unit`：定量结果；`value` 可为数字或字符串；`unit` 必填（可空串）。
- `comparison_target`：比较基准/对象（优于谁、对比什么）。
- `negation`：原文是否否定该关系。
- `modality`：reported（明确报告）/hedged（语气弱）/hypothesized（假设）/inferred（推断）/transferred（转述）。
- `statistical_type`：causal/comparative/predictive/statistical/correlational/proportional/mechanistic 或 null。
- `significance`：如 "p<0.05" / "n.s." / null。
- `evidence_strength`：direct（直接证据）/implied（隐含，慎用）/transferred（转述，不作直接证据）。

## 抽取纪律

1. **只建有证据的关系**：无证据不建边；共现≠关系；综述转述≠直接证据。
2. 支持**跨句关系**（指代解析后跨句连接），但证据 quote 要覆盖关键句。
3. **定量比较**（outperforms/reduces/affects）必须带 metric/value/unit 与条件；缺条件时 `condition` 留空并准备记入 uncertainty。
4. **否定/情态/假设**：原文是假设、推断、被否定时，如实标 modality/negation，不得写成事实。
5. **统计关联 vs 因果**：只有原文明确因果才用 causal/affects；仅相关用 correlates 且 statistical_type=correlational。
6. 复杂事件（多参与实体+条件+结果）可用一条关系承载 qualifiers；不得为凑三元组丢失条件/数值/比较对象。
