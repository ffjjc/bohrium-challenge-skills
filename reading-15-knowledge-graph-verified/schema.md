# SciGraph-Pro 实体与关系词表（人类可读）

本词表与 `schema.json` 一一对应。**原则：优先采用本词表，不擅自扩大正式输出范围**；若正式案例 `task.md` 或 `case.json` 声明了不同的实体/关系词表，以官方声明为准并覆盖本表。

## 实体类型（13）

| key | 中文 | 判别要点 |
|---|---|---|
| paper | 科研文献 | 来源文献本身，用于溯源，一般不作抽取对象 |
| researcher | 研究者/机构 | 作者、课题组、机构、方法命名来源 |
| research_question | 研究问题/任务 | 论文要解决的目标/任务 |
| method | 研究方法 | 算法、流程、实验步骤、表征手段 |
| model | 算法及模型 | 具体算法/计算模型实例（含版本） |
| material | 材料及研究对象 | 物质、样品、体系（含晶型/纯度/版本） |
| equipment | 实验设备 | 仪器、装置、光源、反应器 |
| dataset | 数据集 | 数据集、语料、评测集 |
| condition | 实验条件 | 温度/压力/浓度/光照/剂量等变量 |
| metric | 评价指标 | 被测量/评价/报告的度量 |
| result | 实验结果 | 定量结果、数值结论、发现 |
| concept | 科学概念 | 机制、现象、其他有定义的科学概念 |
| other | 其他科学术语 | 兜底 |

## 关系类型（15）

| key | 中文 | 方向语义 |
|---|---|---|
| uses | 使用 | A 使用 B |
| part_of | 组成 | A 是 B 的一部分 |
| is_a | 属于 | A 是 B 的一种 |
| proposes | 提出 | A（研究者/文献）提出 B |
| compares | 比较 | A 与 B 比较 |
| outperforms | 改善/优于 | A 在指标上优于 B |
| reduces | 降低 | A 降低 B |
| affects | 影响 | A 影响 B |
| validates | 验证 | A 验证 B |
| depends_on | 依赖 | A 依赖 B |
| supports | 支持 | 证据/结果 A 支持结论 B |
| contradicts | 矛盾 | A 与 B 矛盾 |
| evaluates | 评测 | A（指标/方法）评测 B |
| reports | 报告 | A（文献/研究者）报告 B |
| correlates | 统计关联 | A 与 B 统计相关（非因果） |

## 关系限定槽位（qualifiers）

`condition`（条件列表）、`metric`、`value`、`unit`、`comparison_target`（比较对象）、`negation`（否定）、`modality`（情态：reported/hedged/hypothesized/inferred/transferred）、`statistical_type`（因果/比较/预测/统计/相关/比例/机制）、`significance`（统计显著性）、`evidence_strength`（direct/implied/transferred）。

## 硬纪律

1. 每个实质节点/边必须有 `evidence`：`{source_id, paragraph_id, quote}`，quote 必须能在指定段落原文中回查。
2. 数值必须带 `unit` 字段（可空串，不可缺）；不得跨篇搬运数值/条件。
3. 作者自述与转述他人用 `attribution` 区分，转述不得当直接证据。
4. 同名异实体、不同版本材料、不同实验条件结果必须保持独立。
