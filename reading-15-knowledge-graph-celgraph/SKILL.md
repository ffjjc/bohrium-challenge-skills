---
name: celgraph
description: Claim-lattice knowledge graph construction from research papers. Sentences are parsed into clauses, each clause becomes a frame (subject, cue predicate, object, measure, conditions, contrast, polarity, modality, strength); frames are the primary artifact and the node/edge graph is a projection of them. Alignment is hierarchy-aware (same head noun with a strict modifier subset becomes part_of instead of a forced merge), contradictions are only reported inside a lattice node, and answers are generated from the frames that carry evidence. Use when a task asks for a knowledge graph, claim extraction, condition-aware comparison, or cross-paper reconciliation from paper text.
---

# CelGraph · 断言格知识图谱

同一批文献，换一种组织方式：**不先建实体表，而是先建句子框架**。每个框架保留原句的主语、谓词、宾语、数值、条件、对照对象、极性与强度；实体节点和关系边都是框架的投影。这样「证据 → 断言 → 图谱」只隔一跳，任何一条边都能说清它来自哪个子句。

## 0 一条命令完成交付

```bash
python3 <skill-root>/run.py                       # /input -> /app/work -> /app/output
```

五个阶段：`parse`（解析）→ `extract`（类型化提及）→ `frames`（框架/对齐/格/问答）→ `coverage`（词表覆盖）→ `deliver`（result.json + 复核报告）。纯标准库，约 1 秒/篇，无模型请求、无网络。

| 情况 | 行为 |
|---|---|
| 镜像只有 `python` | 用 `python <skill-root>/run.py`，等价 |
| 自定义目录 | `run.py --input /input --work /app/work --out /app/output` |
| 环境自检 | `run.py --selftest`（打印解释器、脚本、三个目录） |
| 某个阶段失败 | 记录错误并继续；`work/logs/<stage>.{out,err}` 留证 |
| 交付失败 | 用已有产物合成契约形状 `result.json`，失败原因写入 `status_reason` |
| 无输入 | 仍写 `result.json`（`status=unable`），退出码 0 |

## 1 核心设计

### 1.1 框架是主语，图谱是视图

一个框架形如：

```json
{"id": "f5", "source_id": "primary", "paragraph_id": "p5",
 "quote": "The Pt/anatase TiO2 photocatalyst achieved a hydrogen evolution rate of 1200 umol g-1 h-1 under a 300 W Xe lamp with a 420 nm cutoff filter.",
 "subject": "n15", "predicate": "outperforms", "object": "n17",
 "measure": {"metric": "rate", "value": "1200", "unit": "umol g-1 h-1"},
 "conditions": [{"variable": "light", "value": "300", "unit": "W",
                 "text": "300 W Xe lamp with a 420 nm cutoff filter"}],
 "contrast": "the P25 benchmark", "polarity": "positive",
 "modality": "asserted", "strength": "quantified"}
```

框架的成立条件是**同一子句内、谓词线索左右各有实体提及，且宾语距离不超过 80 字符**；共现不会被提升为关系。数值的判定排除三类假阳性：化学式下标（`TiO2`）、仪器设定（`300 W`、`420 nm`）、时长副语（`after 6 h`）。

### 1.2 层级对齐，而不是强行合并

`TiO2`、`anatase TiO2`、`Pt/anatase TiO2` 三者既不是同义词、也不能互不相干：

| 判定 | 条件 | 结果 |
|---|---|---|
| `merged` | 规范头名词相同且修饰语集合相同 | 合并为一节点 |
| `part_of` | 头名词相同、修饰语为真子集（晶型/负载/层数差异） | 保留两个节点，新增 `part_of` 边 |
| `undecided` | 头名词相同但修饰语互不包含 | 保留独立节点，记入 uncertainty |
| `distinct` | 头名词不同 | 不做两两判定 |

这条规则直接对应题面的告诫：「同一通用方法/材料术语不代表两篇用了相同物理样品」——所以 `anatase TiO2` 与 `Degussa P25` 不会被合成一个节点。

### 1.3 只在格节点里谈矛盾

框架按（主语头名词，谓词，宾语头名词）聚成格节点。节点内按证据强度排序（`quantified` > `comparative` > `qualitative`），并给出状态：

| 状态 | 含义 |
|---|---|
| `consistent` | 节点内无矛盾 |
| `condition_split` | 数值不同但条件不同 → 并列保留，绝不取平均、绝不合成结论 |
| `conflict` | 数值不同且条件相同 → 真冲突，双方来源都保留 |
| `polarity_conflict` | 同节点内肯定与否定并存 |

不同节点之间不判矛盾——「A 优于 B」与「B 的产率更高」只有在同一节点里才构成冲突。

### 1.4 问题由材料决定

`propose` 从框架生成 5 类问题，不预设答案：`quantified`（哪些断定量化、条件是什么）、`compare`（A 是否优于 B、方向与依据）、`mechanism`（哪些因素被说成影响结果）、`across`（两篇分别怎么陈述同一对象，只并列不合并）、`gap`（哪些比较性断言缺数值、因而无法量化差距）。每个回答都带框架与引文；没有框架时返回 `answered:false` 与 `why`，不用空对象冒充结果。

## 2 输入契约（`/input`，只读）

| 文件 | 含义 |
|---|---|
| `case.json` | `case_id` 与 `output_contract` |
| `corpus-manifest.json` | 各论文 DOI/作者/许可/哈希；根 DOI 属第一篇 |
| `primary-material.json` / `secondary-material.json` | 两篇论文正文段落（`paragraph_id`/`section`/`text`） |
| `material.json` | 汇总索引（分篇文件缺失时回退） |

位置是组织方 **JATS 段落 ID**，不是 PDF 页码；行内公式已线性化，引文按线性化文本回查。

## 3 输出契约（`/app/output`）

`result.json` 必含：`case_id`、`status`（`success/partial/unable/rejected`）、`status_reason`、`input_manifest`、`graph{nodes,edges}`、`frames[]`、`lattice[]`、`alignments[]`、`conflicts[]`、`queries[]`、`answers[]`、`uncertainty[]`、`change_records[]`、`evidence{verified,miss,total,hit_rate,unverified}`、`type_coverage`。

同时产出 `graph-report.md`（人工复核：断言表、格状态、问答与证据、词表覆盖）。`case.json` 声明的 `output_contract` 字段若缺失，按已知别名映射到真实内容（`entities`/`relations`/`triples` → `graph` 等），映射不到的才留空。

## 4 自检清单

- [ ] `result.json` 含 `case_id`、四选一 `status`、`status_reason` 与全部 `output_contract` 字段
- [ ] 每个框架的 `quote` 是其 `(source_id, paragraph_id)` 段落的逐字子串（`evidence.miss` 应为 0）
- [ ] 每条边都能回到某个框架，框架能回到子句
- [ ] `part_of` 边上不出现「样本被当成同一物质」的合并；`undecided` 已记入 `uncertainty`
- [ ] `condition_split` / `conflict` 节点双方来源都在，未取平均
- [ ] 查询 ≥3 且每个有 `found` 与证据；无答案项写明 `why`
- [ ] `type_coverage` 区分「实例化 / 正文提到但未抽出 / 正文未提及」

## 5 预算与依赖

64 请求 / 900 秒对本 Skill 不构成约束：全流程确定性，无模型调用。唯一依赖是 Python 3.8+ 标准库（`argparse/json/re/pathlib/subprocess`）。不读本机绝对路径，不访问网络。

## 6 已知限制

- 只处理**已线性化的正文段落**；不解析 PDF 版面、图像、补充附件或临床数据。
- 谓词线索是封闭表（14 组），表外谓词退回 `qualitative`，不臆造新谓词。
- 数值抽取按「数字 + 单位/指标词」的显式共现，隐含换算（如由曲线积分得速率）不推断。
- 层级对齐只在**共享头名词**的实体对之间判定；跨头名词的同指（如 `P25` 与 `Degussa P25` 之外的情况）需要人工复核，已列入 `undecided`。
