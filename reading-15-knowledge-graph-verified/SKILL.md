---
name: scigraph-pro
description: Evidence-grounded, condition-aware scientific knowledge graph construction from research papers. Deterministic candidate extraction plus LLM adjudication; every node and edge carries paragraph-level verbatim evidence; conservative cross-paper alignment; qualifiers for conditions/values/units/negation; conflict detection with bounded local repair; graph querying, export, incremental update and an assembled result.json. Use when the task asks to build a knowledge graph from one or more research papers and keep every node and edge traceable to source text.
---

# SciGraph-Pro · 文献知识图谱构建

把真实科研论文转成**证据锚定、条件感知、可跨篇对齐、可校验、可查询**的知识图谱。核心原则：每个实质节点与每条边都必须能回到原文 `(source_id, paragraph_id, quote)`；不把不同论文的条件/样本/数值合成一个结论；不确定与冲突显式保留。

两条抽取通道：
- **确定性通道**（`extract_auto.py` / `qualify.py`）：无模型调用，从原文机械抽取带逐字证据的候选实体、关系与限定槽。保证在预算紧张或模型输出偏薄时图谱仍非空、可审计。
- **模型通道**（`prompts/*.md`）：由 Agent 按指令做召回补全与裁决（合并/降级/删除），覆盖确定性规则看不见的同指、隐含关系与语义类型判断。

## 0 一条命令完成交付（先跑这个）

```bash
python3 <skill-root>/run.py                       # /input -> /app/work -> /app/output
```

`run.py` 依次执行阶段 A–F 的全部脚本，产出 `result.json`、`graph.graphml`、`graph.jsonld`、
`graph.png`、`graph-report.md`、`metrics.json`，并打印一行摘要（status / 节点数 / 边数 / 查询数 /
证据 miss）。约 1 秒/篇，**零模型请求、零网络、零第三方包**。

约定与兜底：

| 情况 | 行为 |
|---|---|
| 镜像只有 `python` 没有 `python3` | 用 `python3 <skill-root>/run.py`，二者等价 |
| 输入/输出目录不是默认路径 | `run.py --input /input --work /app/work --out /app/output` |
| 想看环境解析结果 | `run.py --selftest`（打印解释器、脚本清单、三个目录、可写性） |
| 某个阶段失败 | 记录该阶段错误、**继续跑后续阶段**；`work/logs/<stage>.{out,err}` 留证 |
| 装配失败 | 用已有阶段产物合成契约形状的 `result.json`，失败原因写入 `status_reason` 与 `change_records` |
| 完全找不到输入 | 仍写 `result.json`（`status=unable` + 原因），退出码 0 |
| 镜像有 matplotlib | 额外画 `graph.png`；没有则跳过，不影响交付 |

`run.py` 的退出码恒为 0：交付物是否完整由 `result.json` 的 `status` 表达，不用退出码表达。
`main.py` 是同一入口的别名（`python3 main.py` 等价）。整个 Skill 只用标准库，Python 3.8+ 即可。

## 1. 何时使用

任务要求：读两篇（或多篇）论文 → 抽实体/关系 → 跨篇对齐 → 图谱查询 → 交付可复核的 `result.json`。典型输入为 `corpus-manifest.json`、`material.json`、`primary-material.json`、`secondary-material.json`（可选 `secondary-publisher.xml`）。

## 2. 输入契约（`/input`，只读）

| 文件 | 含义 |
|---|---|
| `case.json` | `case_id` 与 `output_contract`（要求输出的字段清单） |
| `task.md` | 本题任务与约束 |
| `corpus-manifest.json` | 各论文 DOI、作者、来源哈希、许可证；根 DOI/title/authors 属**第一篇** |
| `primary-material.json` | 第一篇论文正文段落（`paragraph_id`/`section`/`text`） |
| `secondary-material.json` | 第二篇论文正文段落（新增论文） |
| `material.json` | 两篇正文段落汇总索引（仅当分篇文件缺失时回退） |
| `secondary-publisher.xml` | 原文 XML，供公式/上下标核对（正文已线性化） |

位置是**组织方 JATS 段落 ID**，不是 PDF 页码；不得自造页码。行内公式/上下标已线性化，quote 按线性化文本回查。`parse_input.py` 支持 JSON / JATS XML / 纯文本三种输入形式。

## 3. 输出契约（`/app/output/result.json`）

```json
{
  "case_id": "…", "status": "success|partial|unable|rejected", "status_reason": "…",
  "input_manifest": {"papers": [{"source_id","doi","title","authors","license","hash","role"}]},
  "graph": {"nodes": [{"id","entity_type","canonical_name","surface_forms","sources","attributes","confidence","status"}],
            "edges": [{"id","subject","predicate","object","evidence","qualifiers","confidence","direction_note"}]},
  "alignments": [{"canonical_id","decision","members","basis","confidence"}],
  "conflicts": [{"id","kind","canonical_id","involved","resolution","evidence"}],
  "queries": [{"id","natural_language","type","parameters","result","evidence"}],
  "uncertainty": [{"kind","item"}],
  "change_records": [{"step","kind","item_id","from","to","reason"}],
  "evidence": {"verified","miss","total","unverified"}
}
```

同时产出 `graph.graphml`、`graph.jsonld`、`graph-report.md`（人工复核用）与 `metrics.json`（内部覆盖统计）。`metrics.json` 是自评观测指标，**不是官方分数**。

## 4 执行流程（逐阶段落盘 `/app/work`）

`run.py` 就是下面这些脚本的顺序封装；只有在需要重跑单个阶段或用模型精修时才需要逐条执行。
脚本根 `<skill-root>/scripts`（评测时装在 `/skills/weekly-skill`）；入口在 `<skill-root>/run.py`。

**阶段 A 解析（无模型）**

```bash
python3 <skill-root>/scripts/parse_input.py --input /input --work /app/work
```

产出 `papers.json`、`paragraphs.json`、`meta.json`（含 `case_id`、`output_contract`）。

**阶段 B 确定性抽取底座（无模型）**

```bash
python3 <skill-root>/scripts/extract_auto.py --work /app/work      # entities.json + relations.json
python3 <skill-root>/scripts/verify_evidence.py --work /app/work    # 证据回查，miss 应为 0
python3 <skill-root>/scripts/qualify.py --work /app/work            # 限定槽填充 + uncertainty_items.json
```

**阶段 C 模型精修（可选的必要步骤）**

1. 读 `prompts/extract_entities.md`，对照 `paragraphs.json` **补漏并纠正类型**，改写 `entities.json`。
2. 读 `prompts/extract_relations.md`，补漏关系、纠正方向、标 `attribution`/`modality`/`negation`，改写 `relations.json`。
3. 重跑 `verify_evidence.py`；新增的 quote 必须回查通过（失败的删掉或降级并记 `changes.json`）。
4. 重跑 `qualify.py` 补齐新关系的限定槽。

若时间/预算不足，阶段 B 的结果本身即可交付（`status=partial` 并在 `status_reason` 说明仅用确定性通道）。

**阶段 D 对齐 → 冲突 → 校验**

```bash
python3 <skill-root>/scripts/align.py --work /app/work            # 四信号 + union-find
python3 <skill-root>/scripts/detect_conflict.py --work /app/work   # 12 类冲突
python3 <skill-root>/scripts/validate.py --work /app/work          # 结构校验，error 必须为 0
python3 <skill-root>/scripts/coverage.py --work /app/work          # 词表覆盖矩阵 + 最小证据
```

`undecided`/`conflict` 对按 `prompts/align_review.md` 复核；冲突按 `prompts/conflict_review.md` 做有界局部修订（≤8 次），修正写入 `changes.json`。

**阶段 E 查询（≥3 个，必须实际执行）**

```bash
python3 <skill-root>/scripts/propose_queries.py --work /app/work       # 从图生成候选查询
# 按需编辑 /app/work/queries.json（补自然语言问题、换更贴题的目标）
python3 <skill-root>/scripts/query.py --work /app/work --query-file /app/work/queries.json
```

**阶段 F 交付**

```bash
python3 <skill-root>/scripts/export.py  --work /app/work --out /app/output   # graphml + jsonld
python3 <skill-root>/scripts/assemble.py --work /app/work --out /app/output  # result.json
python3 <skill-root>/scripts/metrics.py  --work /app/work --out /app/output/metrics.json
python3 <skill-root>/scripts/report.py   --work /app/work --out /app/output  # graph-report.md
```

**阶段 G 自检**：按第 8 节清单逐项过；`status` 如实反映完成度。

## 5 查询能力

| type | 回答什么 | 关键参数 |
|---|---|---|
| `by_type` | 某类实体有哪些 | `entity_type` |
| `neighbors` | 某节点直接/多跳关联 | `node`, `depth`, `direction` |
| `path` | 两实体间路径（只报路径，不断言因果） | `from`, `to` |
| `cross_paper` | 同一概念在各论文的陈述并列 | `node` |
| `supported_relation` | A→B 是否有带证据关系 | `subject`, `object` |
| `supporting_sources` | A→B 的全部关系与证据 | `subject`, `object` |
| `quantified` | 带数值的关系（值/单位/条件/比较对象） | `predicate` |
| `conflicts` | 检出的冲突 | `kind` |
| `fulltext` | 证据原文关键词检索 | `keyword` |
| `unresolved` | 图谱明确无法确定的部分 | — |

每个查询结果都带 `evidence`（回引 quote）；无答案时返回 `found: false` 与 `reason`，不用空对象冒充。

## 6 增量更新

```bash
python3 <skill-root>/scripts/incremental.py --work /app/work \
  --new-material /input/tertiary-material.json --source-id tertiary
```

既有节点/边编号与结论保持不变；新概念并入既有节点并追加来源，新实体从 `nN+1` 起编号；全部处置写入 `changes.json`（`node_added`/`node_merged`/`relation_added`）。随后重跑阶段 D–F。

## 7 核心创新

- **A 四信号保守对齐**：类型门 + 精确表面形式 / 缩写匹配 + 上下文相似 + 邻域重叠，union-find 合并。同一类型下**精确同表面形式**即判同指（如「Titanium dioxide」带表面形式「TiO2」与节点「TiO2」）；仅缩写推断需上下文或邻域支持；同名异实体、不同晶型/版本/样本不合并。
- **B 限定关系**：条件/数值/单位/比较对象/否定/情态/统计类型/显著性/证据强度作为关系一级字段；同一句中「条件数值」（如 300 W 灯）与「结果数值」（如 1200 umol g-1 h-1）显式区分，未报告项留空并记 uncertainty。
- **C 冲突检测 + 有界局部纠错**：12 类冲突（数值/条件/结论/同名异实体/方向错误/单位不一致/因果-相关混淆/缺条件/无据关系/重复节点/重复关系/源内矛盾），冲突保留双方来源绝不取平均；纠错次数受限且全部留痕。
- **D 双通道抽取**：确定性通道保证召回下限与零幻觉证据；模型通道提升语义召回与裁决质量。二者共用同一证据校验与结构校验，任何来源的节点/边都必须通过 quote 回查。

## 8 最终自检清单

- [ ] `result.json` 含 `case_id`、`status`（四选一）、`status_reason`，及全部 `output_contract` 字段。
- [ ] 每个节点/边都有 `evidence`；`verify_evidence.py` 的 miss=0（或剩余 miss 已记入 `uncertainty`）。
- [ ] 实体覆盖原文实际出现的类型（13 类词表）；关系方向与原文一致。
- [ ] 跨篇对齐有 `merged/distinct/conflict/undecided` 与 `basis.rationale`。
- [ ] 冲突保留双方来源；`change_records` 记录全部修正。
- [ ] 查询 ≥3 个且实际执行，每个有自然语言问题、结果子图与证据；无结果项显式说明。
- [ ] `validation.json` 无 error；`metrics.json` 已生成。
- [ ] `graph-report.md` 已生成，可人工复核。
- [ ] 未报告项在 `uncertainty` 中，未被写成事实；未伪造页码。

## 9 预算控制（64 请求 / 900s / 16384 tokens）

- 阶段 A/B/D/E/F 全部无模型调用，可在数秒内完成，构成保底交付。
- 阶段 C 是唯一消耗预算的环节：两篇抽取 ≤36 请求，回查 ≤6，对齐复核 ≤8，条件/冲突 ≤6，查询改写 ≤4，纠错兜底 ≤4。
- 每阶段结束立即落盘；超时从最近检查点继续，不编造缺失数据。

## 10 异常处理

| 情况 | 处置 |
|---|---|
| `secondary-material.json` 缺失 | 回退 `material.json`；仍缺失则 `status=partial` 并记 `uncertainty` |
| 仅有 XML/纯文本 | `parse_input.py` 自动解析 JATS `<p>` 或按空行分块 |
| quote 回查失败 | 删除该节点/边或降级为 `evidence_strength=implied`，记 `change_records` |
| 同名无法判定 | `undecided`，保留独立节点 |
| 跨篇数值冲突 | `kept_distinct` + 双方来源，不取平均 |
| 查询无结果 | `found:false` + `reason`，如实说明 |
| 时间不足 | 用阶段 B 结果装配 `partial`，在 `status_reason` 说明限制 |

## 11 依赖

纯 Python 3.8+ 标准库（json/re/argparse/collections/pathlib/hashlib/subprocess/xml.etree）。无第三方包、无网络、无外部 API、无本机绝对路径依赖；`matplotlib` 若存在则额外输出 `graph.png`，缺失时自动跳过。入口 `run.py` / `main.py`，不需要 shell 脚本或可执行位。

## 12 覆盖矩阵与最小证据（v2 新增）

评审对图谱最常问的两件事，这里用可机器核对的方式回答，而不是写在说明里：

**（1）某个类型是漏抽了，还是材料里本来没有？** `coverage.py` 对 `schema.json` 的 13 类实体与 15 类关系逐项判定三态：

| 状态 | 判据 | 含义 |
|---|---|---|
| `instantiated` | 图中有该类实例 | 已抽取 |
| `mentioned_not_extracted` | 图外，但正文命中该类的线索词 | **漏抽**，列入 `uncertainty` |
| `not_mentioned` | 正文也未命中线索词 | 材料未涉及，不是缺陷 |

结果写入 `coverage.json`，并由 `assemble.py` 挂到 `result.json` 的 `type_coverage` 字段。

**（2）引文真的在说这条边吗？** 引文逐字回查只保证「这句话存在」，不保证它同时提到边的两端。`coverage.py` 另外计算**最小证据**：对每条边检查其 quote 是否同时包含主语与宾语的任一表面形式，不满足的逐条列出缺失端，写入 `evidence.minimal_span`（`both_endpoints_in_quote` / `edges` / `not_minimal`）。

这两项都只读图谱、不改图谱：覆盖矩阵报告缺口，最小证据报告证据强度，修不修由人决定。

## 参考

- `schema.md` / `schema.json`：13 实体 / 15 关系 / 限定槽 / 冲突类型 / 状态取值。
- `queries.template.json`：查询模板。
- `examples/README.md`：最小调用示例（合成数据，标明为示例）。
- `README.md`：目录结构、快速使用、适用范围与限制。
