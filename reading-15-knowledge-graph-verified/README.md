# SciGraph-Pro · 文献知识图谱构建 Skill

从真实科研论文构建**证据锚定、条件感知、可跨篇对齐、可校验、可查询**的知识图谱。纯 Python 标准库，无第三方依赖，可独立复用。

## 目录结构

```
SKILL.md                 入口：契约、流程、查询能力、创新、自检、预算、异常
README.md                本文件：结构、快速开始、适用范围与限制
run.py                   单一入口：一条命令跑完 A–F 并保证产出 result.json
main.py                  run.py 的别名入口
schema.json              机器可读词表（13 实体 / 15 关系 / 限定槽 / 冲突类型 / 状态）
schema.md                人类可读词表与抽取纪律
queries.template.json    查询设计模板（10 类查询）
scripts/
  common.py              共享工具（规范化、quote 回查、hash、原子读写）
  parse_input.py         输入解析（JSON / JATS XML / 纯文本三通道回退）
  extract_auto.py        确定性实体/关系候选抽取（无模型，逐字证据）
  verify_evidence.py     证据回查（逐字命中 + 线性化容差）
  qualify.py             限定槽填充（指标/数值/单位/条件/比较对象/否定/情态/显著性）
  align.py               四信号保守对齐 + union-find
  detect_conflict.py     冲突检测（12 类）
  validate.py            结构校验（引用完整性/单位守恒/取值受控）
  propose_queries.py     从图生成可执行查询集
  query.py               查询执行（10 种类型，带证据，无答案显式说明）
  export.py              导出 graph.graphml + graph.jsonld
  assemble.py            装配 result.json（含 output_contract + case_id）
  metrics.py             内部覆盖统计（自评观测，非官方分数）
  report.py              生成 graph-report.md（人工复核用）
  incremental.py         增量更新（保留既有编号，记录合并/新增）
  bundle_check.py        资源限制自检（≤50 文件 / 500KB / 2MB / 无符号链接 / UTF-8）
prompts/
  extract_entities.md    实体抽取指令（13 类判别、穷尽、逐字 quote）
  extract_relations.md   关系抽取指令（15 谓词、限定槽、证据纪律）
  align_review.md        对齐复核（undecided/conflict 裁决）
  qualify_review.md      条件与限定槽补齐
  conflict_review.md     冲突复核与有界局部纠错
examples/README.md       最小调用示例（合成数据，标明为示例）
```

## 快速开始

```bash
python3 <skill-root>/run.py            # 一条命令：/input -> /app/work -> /app/output
```

约 1 秒/篇，零模型请求；结束时打印 `status / 节点 / 边 / 查询 / 证据 miss` 一行摘要。产物：
`result.json`、`graph.graphml`、`graph.jsonld`、`graph.png`（有 matplotlib 时）、`graph-report.md`、`metrics.json`。

需要重跑单个阶段或做模型精修时，逐条执行（与 `run.py` 内部顺序一致）：

```bash
SK=<skill-root>       # 评测时 = /skills/weekly-skill
python3 $SK/scripts/parse_input.py     --input /input --work /app/work
python3 $SK/scripts/extract_auto.py    --work /app/work
python3 $SK/scripts/verify_evidence.py --work /app/work
python3 $SK/scripts/qualify.py         --work /app/work
python3 $SK/scripts/align.py           --work /app/work
python3 $SK/scripts/detect_conflict.py --work /app/work
python3 $SK/scripts/validate.py        --work /app/work
python3 $SK/scripts/propose_queries.py --work /app/work
python3 $SK/scripts/query.py           --work /app/work --query-file /app/work/queries.json
python3 $SK/scripts/export.py          --work /app/work --out /app/output
python3 $SK/scripts/assemble.py        --work /app/work --out /app/output
python3 $SK/scripts/metrics.py         --work /app/work --out /app/output/metrics.json
python3 $SK/scripts/report.py          --work /app/work --out /app/output
```

前 8 步无需模型调用，数秒内产出可交付图谱；`prompts/` 用于在此基础上补召回与裁决（见 SKILL.md 阶段 C）。
镜像只有 `python` 时把 `python3` 换成 `python`；`python3 <skill-root>/main.py` 与入口等价。

## 三层模型

- **L0 证据层**：论文元数据、段落、原文片段、许可、哈希（`papers.json` / `paragraphs.json`）
- **L1 概念层**：规范化实体 + 表面形式 + 对齐决策（`entities.json` / `alignments.json`）
- **L2 陈述层**：带条件/否定/不确定性/证据的限定关系（`relations.json`）

跨篇合并只发生在 L1；L2 陈述**永不跨篇合并**。

## 适用范围

- 适用：两篇或多篇科研论文的实体/关系抽取、别名归一、跨篇对齐、证据绑定、图谱查询、增量更新；输入为 JATS 段落文本（JSON / XML / 纯文本）。
- 限制：不推断图像像素、补充附件、底层临床或实验数据；无 PDF 页码时不伪造页码；未报告与无法判断项显式保留在 `uncertainty`。
- 依赖：Python 3.8+ 标准库；无第三方包、无网络、无外部 API、无本机绝对路径。
