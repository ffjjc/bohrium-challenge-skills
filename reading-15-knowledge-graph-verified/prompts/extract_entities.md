# 实体抽取指令（模块3）

从 `/app/work/paragraphs.json` 的段落流中**穷尽**抽取科研实体，写入 `/app/work/entities.json`。目标：覆盖原文中真实出现的全部科研对象（研究者、材料、方法、任务、指标、结论等），一个不漏、一个不造。

## 输出格式

```json
{"entities": [
  {"id": "n1", "entity_type": "method", "canonical_name": "hydrothermal synthesis",
   "surface_forms": ["hydrothermal synthesis", "hydrothermal method"],
   "sources": [{"source_id": "primary", "paragraph_id": "p3", "quote": "synthesized via a hydrothermal method", "attribution": "author_asserted"}],
   "attributes": {}, "confidence": 0.95, "status": "confirmed"}
]}
```

- `id`：本次抽取内唯一，形如 `n1..nN`（跨论文连续编号，用于后续跨篇对齐）。
- `entity_type`：取值见 `schema.md`（paper/researcher/research_question/method/model/material/equipment/dataset/condition/metric/result/concept/other）。
- `canonical_name`：规范化名称（英文为主，保留原文术语）；`surface_forms`：原文出现的**全部**变体（全称、缩写、大小写、带版本号写法）。
- `sources[].quote`：**原文逐字片段**（含该实体出现处的短语，20–200 字符），必须能在 `paragraph_id` 对应段落中逐字回查。
- `sources[].attribution`：`author_asserted`（作者自述）或 `cited_transfer`（转述他人/综述引述）。
- `status`：`confirmed`（有证据）/`uncertain`（证据弱）/`inferred`（推断，慎用，尽量不用）。

## 类型判别（按此顺序，先看语义再看词形）

1. 是**被研究的物质/样品/体系**（含晶型/纯度/版本/型号）→ `material`。例：anatase TiO2、Degussa P25、few-layer MoS2、perovskite film。
2. 是**算法/流程/实验步骤/表征手段**→ `method`；若是**具体算法/计算模型的实例（含版本）**→ `model`。例：hydrothermal synthesis、photodeposition→method；BERT-base→model。
3. 是**仪器/装置/光源/反应器**→ `equipment`。例：300 W Xe lamp、XRD。
4. 是**被测量/评价/报告的度量**→ `metric`（如 hydrogen evolution rate、accuracy）；**定量结果/数值结论**→ `result`（如 1200 umol g-1 h-1 这个值本身）。
5. 是**实验条件变量**（温度/压力/浓度/光照/剂量）→ `condition`。
6. 是**研究者/课题组/机构/方法命名来源**→ `researcher`。
7. 是**论文要解决的目标/任务**→ `research_question`；**数据集/语料/评测集**→ `dataset`；**机制/现象等有定义的科学概念**→ `concept`；兜底 → `other`。
8. **数值与单位本身不是独立实体**（它们属于 `condition`/`result` 或关系限定槽）；但「数值 + 单位 + 对象」若作为被报告的度量结果可整体作 `result`。

## 抽取纪律

1. 实体必须**真实出现在原文**，禁止用常识补全；保留原文表述，`canonical_name` 不作过度规范化。
2. **穷尽**：同一类型下不要只抽代表；逐段扫描，凡符合上述判别的科研对象都要抽。
3. **复合术语整体抽**（"perovskite solar cell"、"photocatalytic hydrogen evolution"），不拆碎；但组成关系（如 TiO2 是 P25 的组分）留待关系层表达。
4. **缩写与全称**：全称与缩写都进 `surface_forms`；全称定义处（"full form (ABBR)"）单独记一条 quote。
5. **版本/晶型/纯度/型号是不同实体**（"anatase TiO2" 与 "Degussa P25"、"1 wt% Pt" 与 "bulk Pt" 不合并），差异体现在 `canonical_name`。
6. **跨句指代**：代词/指代回指同一实体时归并（quote 记指代句）；不因名称不同而漏并，也不因名称相同而错并（后者交对齐模块）。
7. **同名多义**按上下文定类型（如 "MAP" 可为 metric 或 concept）；类型存疑标 `status=uncertain`。

## 数量建议

每篇论文一般应抽出 15–40 个实体；若明显偏少，说明漏抽，回补。覆盖 `researcher/method/material/metric/condition/result/concept` 等主要类型。
