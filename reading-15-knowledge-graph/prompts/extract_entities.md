# 实体抽取指令（模块3）

从 `/app/work/paragraphs.json` 的段落流中抽取科研实体，写入 `/app/work/entities.json`。

## 输出格式

```json
{"entities": [
  {"id": "n1", "entity_type": "method", "canonical_name": "hydrothermal synthesis",
   "surface_forms": ["hydrothermal synthesis", "hydrothermal method"],
   "sources": [{"source_id": "primary", "paragraph_id": "p3", "quote": "synthesized via a hydrothermal method", "attribution": "author_asserted"}],
   "attributes": {}, "confidence": 0.95, "status": "confirmed"}
]}
```

- `id`：本次抽取内唯一，形如 `n1..nN`。
- `entity_type`：取值见 `schema.md`（paper/researcher/research_question/method/model/material/equipment/dataset/condition/metric/result/concept/other）。
- `canonical_name`：规范化名称（英文为主，保留原文术语）；`surface_forms`：原文出现的全部变体（含缩写、大小写、带版本号写法）。
- `sources[].quote`：**原文逐字片段**（含该实体出现处的短语，20–200 字符为宜），必须能在 `paragraph_id` 对应段落中逐字回查。
- `sources[].attribution`：`author_asserted`（作者自述）或 `cited_transfer`（转述他人/综述引述）。
- `status`：`confirmed`（有证据）/`uncertain`（证据弱）/`inferred`（推断，慎用）。

## 抽取纪律

1. 实体必须**真实出现在原文**，禁止用常识补全概念；保留原文表述。
2. **复合术语**按整体抽取（如 "perovskite solar cell"、"photocatalytic hydrogen evolution"），不拆碎。
3. **缩写与全称**：全称和缩写都进 `surface_forms`；全称定义处（"full form (ABBR)"）一并记录 quote。
4. **版本/晶型/纯度**：不同版本、晶型、纯度、型号是不同实体（如 "anatase TiO2" 与 "Degussa P25" 不可合并），在 `canonical_name` 中体现差异。
5. **数值与单位**本身不是实体，属于 `condition`/`result`/关系限定槽，不要单抽成实体。
6. **跨句指代**：代词/指代回指同一实体时归并到该实体（在 quote 中记录指代句）。
7. 不依赖大小写或固定关键词；用语义判断类型（如 "MAP" 在不同论文可能指 metric 或 concept，须按上下文定类型）。
