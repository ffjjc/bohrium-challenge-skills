# 关系抽取指令（模块5/6）

基于 `/app/work/entities.json` 与 `/app/work/paragraphs.json`，抽取**有证据支持**的关系，写入 `/app/work/relations.json`。目标：连得对——关系类型、方向、适用条件与原文一致，不把共现、转述或推测当直接证据。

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
- `subject`/`object` 必须引用 `entities.json` 的实体 id；方向按 `schema.md` 语义（主语→宾语）。
- `evidence[].quote` 为**原文逐字证据**，要能「证明该关系成立」，而非仅两实体同现。一条关系可有多个证据。

## 谓词选用（先判断语义类别）

- **使用/评测/依赖**：`uses`（方法/材料/设备用于任务）、`evaluates`（指标/方法评测任务/模型）、`depends_on`（前提/输入依赖）。
- **组成/上下位**：`part_of`（部件→整体）、`is_a`（下位→上位）。
- **比较/优劣**：`outperforms`（A 在指定指标优于 B）、`compares`（中性比较）、`reduces`（A 降低 B 的某指标）。
- **因果/影响/关联**：`affects`（明确因果影响）、`correlates`（仅统计相关，非因果）、`validates`（验证结论/假设）。
- **命题/报告**：`proposes`（提出方法/模型/问题）、`reports`（报告结果/指标）、`supports`（证据支持结论）、`contradicts`（矛盾）。

## 限定槽（qualifiers，模块6/创新B）

- `condition`：`[{"variable":"light source","value":"300 W Xe","unit":""}, ...]`，记录关系成立的实验条件。
- `metric/value/unit`：定量结果；`value` 可数字或字符串；`unit` 必填（可空串）。
- `comparison_target`：比较基准（优于谁、相对什么）。
- `negation`：原文是否否定该关系（"did not improve" → negation=true）。
- `modality`：reported（明确报告）/hedged（语气弱）/hypothesized（假设）/inferred（推断）/transferred（转述）。
- `statistical_type`：causal/comparative/predictive/statistical/correlational/proportional/mechanistic 或 null。
- `significance`："p<0.05" / "n.s." / null。
- `evidence_strength`：direct（直接证据）/implied（隐含，慎用）/transferred（转述，不作直接证据）。

## 抽取纪律

1. **只建有证据的关系**：无证据不建边；共现≠关系；综述转述（cited_transfer）≠直接证据（可用 `evidence_strength=transferred` 显式标注，但不计入正确性）。
2. **方向**：主语→宾语必须与原文语义一致；方向存疑写 `direction_note`。
3. **穷尽**：逐段扫描，凡有明确动词/比较/因果/组成/报告语义的关系都要抽；不要只抽最显眼的几条。
4. **定量比较**（outperforms/reduces/compares/affects）必须带 `metric/value/unit` 与 `condition`；缺条件时 `condition` 留空并在 qualify_review 阶段处理。
5. **否定/情态/假设**：原文是假设、推断、被否定时，如实标 `modality`/`negation`，不得写成事实。
6. **统计关联 vs 因果**：只有原文明确因果才用 causal/affects；仅相关用 `correlates` + `statistical_type=correlational`。
7. **复杂事件**（多参与实体 + 条件 + 结果）用一条关系承载 qualifiers；不得为凑三元组丢失条件/数值/比较对象。
8. **证据 quote 长度**：足以覆盖主语、谓语、宾语与关键限定（30–300 字符为宜）。

## 数量建议

每篇论文一般应抽出 10–30 条关系；定量关系（outperforms/reduces/reports/compares）优先，每条都要能回查证据。
