---
name: sci-polish-pro
description: 双通道学术润色：确定性规则通道与模型改写通道共用同一套不变量校验，任何改动若移动数值、引用、情态档位或因果强度即回滚。读取案例 output contract 与 Markdown/LaTeX/DOCX/PDF 材料，交付成稿、逐条证据、术语表与可复现基准。当任务要求润色、改写、语言编辑学术文本，或要求证明改写未改变原意时使用。
---

# SciPolish-Pro v4：双通道 + 可复现基准

一句话：**两个改写通道，一个校验器，一套可复跑的基准。**

- 确定性通道（`autofix`）：主谓一致、情态动词后接原形、冠词、重复词、标点间距。零模型请求，秒级。
- 模型通道（`edits.json`）：句级改写，用于需要判断的清晰度、连贯与语域问题。
- 两条通道的产物都经过同一组不变量校验；改动越界即回滚原文，并在记录里留下原因。
- 基准（`polish.py bench`）：9 条合成句子，含 3 类"必须不动"的陷阱，直接在包内可跑，输出修正率、守恒率与过度修改率。

## 何时使用

适用：摘要、方法、结果、讨论、引言、基金段落、审稿回复的润色与语言编辑；需要逐条修改理由；需要证明改写没有改变数字、引用、情态与因果。

不适用：从零写作、翻译、编造数据、判断科学结论。

## 一次运行

```bash
export SKILL_DIR=/skills/weekly-skill
python3 "$SKILL_DIR/polish.py" run --case /input/case.json --task /input/task.md \
  --work /app/work --publish /app/output
```

分步：

```bash
python3 "$SKILL_DIR/polish.py" plan  --case /input/case.json --work /app/work   # 解析+诊断+锁定+确定性提案
python3 "$SKILL_DIR/polish.py" apply --work /app/work --publish /app/output     # 校验+装配+报告+自检
python3 "$SKILL_DIR/polish.py" check --work /app/work                           # 只看自检
```

## 契约

先读 `/input/case.json` 的 `output_contract`：键名、层级、类型原样镜像。契约缺失时用五字段模式（`case_id`/`result`/`evidence`/`status`/`uncertainties`）并在 `uncertainties` 说明。

`result.json` 装配规则：

1. 顶层 `case_id` 必须等于输入案例编号；
2. `result` 内按契约键填正文、改动、术语、校验；
3. 契约把 `changes` 定义为对象数组时，逐条映射 `unit_id/before/after/reason/type`；
4. 数组为空表示原文无需改动，不视为缺字段；
5. 根层同时保留 `verification` 与 `evidence`，评审按任一路径都能取到。

## 产物

`manuscript.md`（成稿）、`changes.csv`（逐条改动）、`fidelity_checklist.md`（保真核对）、`glossary.tsv`（术语表）、`ledger.json`（含 `ops` 的全记录）、`result.json`（契约装配）、`qa_report.md`（人读报告）、`selfcheck.json`（哈希与错误）。

## 校验

| 类别 | 判定 | 失败动作 |
| --- | --- | --- |
| 数值/单位/公式 | 占位符逐一保留且只出现一次 | 回滚该单元 |
| 引用/图表 | `[n]`、`Fig. 1a`、`Table 2` 原位 | 回滚 |
| 情态 | 0 推测 – 4 证明，不跨级 | 回滚 |
| 因果 | 强因果/弱因果/相关，不互换 | 回滚 |
| 否定/范围/量词 | 不丢失、不新增 `any/all` | 回滚 |
| 比较方向 | 不反转 | 回滚 |
| 实体/术语 | 名称不换近形词，术语全文一形 | 回滚或标冲突 |
| 编辑预算 | L1 0.15 / L2 0.45 / L3 0.65 | 回滚 |
| 可追溯 | 每条改动有原文、改文、类型、理由 | 拒收 |

## 自证：包内基准

```bash
python3 "$SKILL_DIR/polish.py" bench
```

当前结果（2026-12-04，作者机器）：

```
cases  fixed  kept  over_edit  selfcheck_pass
9      9      9     0          9
```

- **fixed**：该修的（主谓一致、情态+原形、冠词、重复词、标点）是否都修到；
- **kept**：数值、引用、`may`、`associated with`、`not` 等受保护串是否逐字保留；
- **over_edit**：本不该改的句子是否被改动。

基准用合成句子，不是任何正式案例的答案；它的作用是让"没改坏"可被复跑验证，而不是替代平台评测。

## 失败模式

| 症状 | 动作 |
| --- | --- |
| `no manuscript payload found` | 用 `--case` 指向稿件；核对 `materials` 相对路径 |
| 占位符缺失/重复 | 从 `masked.json` 复制原文，逐个放回 |
| `HEDGE`/`CAUS` 回滚 | 换回同档表达，或保留原文并记 `flags.json` |
| `OVER_EDIT` | 改为局部替换 |
| 契约字段缺失 | 对照 `output_contract` 补键；空数组不算缺失 |
| PDF 无文本层 | `status=partial`，在 `uncertainties` 说明 |
| 两轮仍失败 | 回滚并记录，不绕过校验 |

## 预算

64 次模型请求、900 秒、单次回复 16384 tokens。确定性通道零请求；模型通道按章节分批，每批 ≤20 单元；`>8 000` 词只改摘要、结论与 L2 以上。

## 示例（合成）

```bash
python3 "$SKILL_DIR/polish.py" demo --work /tmp/demo
```

输出（节选，非正式案例）：

```
Graphene oxide membranes were prepared by vacuum filtration.
The water flux of the membranes was measured at 1 bar, and the rejection of NaCl reached 92.4% (Fig. 1a).
It is possible that surface charge may play a role in ion rejection.
```

三处错误被修正，`1 bar`、`92.4%`、`Fig. 1a`、`possible` 原样保留。

## 文件

| 路径 | 作用 |
| --- | --- |
| `polish.py` | 唯一入口：run / plan / apply / check / demo / bench |
| `scripts/autofix.py` | 确定性通道 |
| `scripts/verify.py` | 不变量校验与回滚 |
| `scripts/extract.py` | DOCX/PDF/LaTeX/表格读取 |
| `scripts/compose.py`、`assemble.py`、`report.py`、`selfcheck.py` | 记录、契约装配、报告、自检 |
| `polish.py bench` | 可复跑基准（内置 9 条句子） |
| `references/` | 守恒规则、情态阶梯、方法说明 |

## 边界

规则通道只覆盖确定性错误；语义层面的逻辑跳跃需要模型通道或人工确认；情态词表上下文无关，可能保守回滚；不判断科学结论是否正确。

## 版本

`4.0.0`。相对 v3：单一入口、双通道显式分离、包内基准、`demo` 自检、中文短语料可读。
