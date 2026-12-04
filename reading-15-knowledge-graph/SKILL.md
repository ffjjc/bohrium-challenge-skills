---
name: scigraph-pro
description: Evidence-grounded, context-aware scientific knowledge graph construction from research papers. Extracts entities and relations with paragraph-level verbatim evidence, conservatively aligns entities across papers, models experimental conditions/values/units/negation/uncertainty, detects cross-paper conflicts, validates the graph, runs queries, and assembles a machine-readable result.json. Use when the task asks to build a knowledge graph from one or more research papers and to keep every node/edge traceable to source text.
---

# SciGraph-Pro

从真实科研论文构建**证据锚定、条件感知、可跨篇对齐、可校验**的知识图谱。核心原则：每个实质节点和边都必须能回到原文 `(source_id, paragraph_id, quote)`；不把不同论文的条件/样本/数值合成一个结论；不确定与冲突显式保留。

## 何时使用

任务要求：读论文 → 抽实体/关系 → 跨篇对齐 → 图谱查询 → 交付可复核结果（典型为 `result.json`）。输入含 `corpus-manifest.json`、`material.json`、`primary-material.json`、`secondary-material.json`（及可选 `secondary-publisher.xml`）。

## 输入输出

- 输入：`/input/case.json`、`/input/task.md`，以及题目提供的论文材料文件（均在 `/input` 下）。
- 工作区：`/app/work`（中间文件）；输出：`/app/output`（`result.json` + 图谱文件）。
- 脚本根：`<skill-root>/scripts/`（评测时 skill 安装在 `/skills/weekly-skill`）。用 `python <skill-root>/scripts/<name>.py` 调用。

## 执行流程（按顺序，逐阶段落盘）

1. **解析输入**（模块1）
   `python scripts/parse_input.py --input /input --work /app/work`
   产出 `papers.json`（元数据）、`paragraphs.json`（段落流，每段含 `source_id/paragraph_id/section/text`）、`meta.json`。读取 `meta.json` 的 `case_id` 与 `output_contract`。

2. **抽取实体**（模块3）：读 `prompts/extract_entities.md`，按 `schema.md` 实体词表从段落流抽取，写 `/app/work/entities.json`。

3. **抽取关系**（模块5/6）：读 `prompts/extract_relations.md`，抽取带限定槽（条件/数值/单位/比较对象/否定/情态）的关系，写 `/app/work/relations.json`。

4. **证据校验**（模块6）：`python scripts/verify_evidence.py --work /app/work`
   逐条检查 quote 是否能在指定段落回查。有 miss（退出码 1）时按报告修正或降级，再重跑直到通过或显式记入 `uncertainty`。

5. **实体消歧**（模块4，创新A）：`python scripts/align.py --work /app/work`
   产出 `align_signals.json`（候选对+信号）与 `alignments.json`（merged/distinct/conflict/undecided）。对 `undecided`/`conflict` 用 `prompts/align_review.md` 复核后改写 `alignments.json`。

6. **条件补齐**（模块6，创新B）：对关系回读原文，用 `prompts/qualify_review.md` 补齐缺失限定槽；原文未报告则留空并记入 `uncertainty`。

7. **冲突检测**（模块8，创新C）：`python scripts/detect_conflict.py --work /app/work` → `conflicts.json`。用 `prompts/conflict_review.md` 做**局部修订**（有限次），把修正记录写入 `/app/work/changes.json`，**不要整体重建**。

8. **结构校验**（模块9）：`python scripts/validate.py --work /app/work` → `validation.json`。有 error 必须修复；warning 记录不阻塞。

9. **查询**（模块10）：准备 `queries.json`（≥3 个真实查询，含自然语言问题与类型/参数），
   `python scripts/query.py --work /app/work --query-file /app/work/queries.json` → `queries_results.json`。
   多跳路径只报告路径，不自动当作因果推断。

10. **导出与装配**（模块9/11/12）：
    `python scripts/export.py --work /app/work --out /app/output`（graph.graphml + graph.jsonld + 可选 png）
    `python scripts/assemble.py --work /app/work --out /app/output`（result.json）

11. **最终自检**：确认 `result.json` 含 `case_id/status/graph/alignments/conflicts/queries/uncertainty/change_records/evidence`；`status` 用 success/partial/unable/rejected 之一，并给出 `status_reason`。

## 硬纪律（关系"结果正确性"）

- 每个实质节点/边必须有 `evidence[{source_id, paragraph_id, quote}]`，quote 原文可回查；无法回查 → 降级/丢弃，记 `change_records`。
- 数值必须带 `unit` 字段（可空串）；条件/数值/单位只来自原文，**不跨篇搬运**。
- 作者自述 vs 转述他人用 `attribution` 区分；转述不当直接证据。
- 不因共现就建立关系；不因多数论文报告某结果就删除其他论文的负面发现。
- 同名异实体、不同版本材料、不同实验条件结果保持独立；无法判断的合并记 `undecided`。

## 预算控制（64 请求 / 900s / 16384 tokens）

- 每个阶段结束立即落盘 `/app/work`；超时/断点从最近检查点继续，绝不编造缺失数据。
- 单篇抽取分块进行，块间用 `paragraph_id` 拼接，避免单次响应溢出。
- 建议请求分配：两篇抽取 ≤36、证据回查 ≤6、对齐 ≤8、条件/冲突 ≤6、查询 ≤4、纠错兜底 ≤4。

## 异常处理

- 材料缺失 → `status=partial` + `uncertainty` 记缺失字段，处理可得部分。
- 解析失败/同名无法判定/查询无结果 → 显式说明，不伪造。
- 冲突 → 保留来源并标记，不擅自选一方为真。

## 依赖

纯 Python 标准库（json/re/argparse/collections/pathlib/hashlib/xml）。无第三方包、无网络、无外部 API、无绝对路径依赖。
