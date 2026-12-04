---
name: sci-polish-pro
description: 对科研稿件做可核验的学术语言润色（英文或中文）。先读案例的 output contract，再解析 Markdown/LaTeX/DOCX/PDF 材料，按句切分、规则诊断、分级改写、不变量校验、契约装配，产出成稿、逐条修改记录、术语表、保真核对表与质量报告。当任务要求润色、改写、语言编辑论文摘要/方法/结果/讨论/引言，或要求逐条说明修改理由时使用。
---

# SciPolish-Pro

定位：**先保证没改坏，再谈改得好**。脚本负责切分、诊断、锁定、校验与装配，模型只做句级判断；没有模型参与时，确定性规则也能产出一份可用成稿。

## 何时使用

适用：润色、改写、语言编辑、学术表达改进；输入是摘要、方法、结果、讨论、引言、基金段落或审稿回复；需要"成稿 + 逐条修改说明 + 保真核对"。

不适用：从零写作、翻译、编造数据、判断科学结论、撰写审稿意见。

## 快速开始

```bash
export SKILL_DIR=/skills/weekly-skill
export WORK=/app/work

# 一次运行：解析 → 诊断 → 分级 → 锁定 → 确定性修正 → 校验 → 装配 → 报告 → 自检
python3 "$SKILL_DIR/scripts/run_all.py" --case /input/case.json --task /input/task.md \
  --work "$WORK" --publish /app/output

# 只想到此为止、由模型接手的场景：
python3 "$SKILL_DIR/scripts/run_all.py" --case /input/case.json --task /input/task.md \
  --work "$WORK" --no-auto
```

默认路径不需要模型：`autofix` 会对主谓一致、冠词、重复词、标点间距等确定性错误直接给出修正，`verify` 再逐条核对；模型改写（`edits.json`）始终优先于自动修正。

## 六步工作流

1. **读契约**：打开 `/input/case.json`，抄下 `output_contract` 的键名、层级与类型；缺契约时用五字段规范模式并在 `uncertainties` 说明。
2. **解析材料**：`ingest.py` 读取 `materials` 列表、同目录 `materials/` 或单文件输入；支持 `.md .txt .tex .docx .pdf .json .tsv .csv`。PDF 无文本层时记 `status=partial`，不猜内容。
3. **诊断分级**：`diagnose.py` 输出缺陷类型、严重度、定位；`policy.py` 定 L0–L3 与编辑预算；`lock.py` 把数值、单位、引用、图表指针、公式替换为占位符。
4. **改写**：默认由 `autofix.py` 做确定性修正；模型可读 `editing_brief.md`，写 `$WORK/edits.json` 覆盖或补充。
5. **校验**：`verify.py` 逐单元比对硬不变量（数值、单位、引用、公式、情态、因果、否定、范围、比较方向、实体、结合域、术语），超预算或跨级即回滚原文。
6. **交付**：`compose.py` → `assemble.py` → `report.py` → `selfcheck.py`，写出全部产物并在 `/app/output` 落盘。

## 输出契约

| 文件 | 内容 | 谁读 |
| --- | --- | --- |
| `manuscript.md` | 润色后的完整文本 | 作者 / 评审 |
| `changes.csv` | 单元、位置、级别、类型、原文、改文、理由、校验 | 复核 |
| `fidelity_checklist.md` | 每类不变量的检查范围 | 复核 |
| `glossary.tsv` | 术语表（源词、译词、缩写、出处） | 全篇一致性 |
| `ledger.json` | 机器可读全记录（含 `ops`） | 二次处理 |
| `result.json` | 按 `output_contract` 装配 | 平台 |
| `qa_report.md` | 人读质量报告 | 评审 |
| `selfcheck.json` | 文件哈希、错误与警告 | 运行状态 |

`result.json` 规则：镜像契约键名与嵌套；契约把 `changes` 定义为对象数组时逐条映射 `unit_id/before/after/reason/type`；根层同时保留 `case_id`、`verification`、`evidence`，避免评审猜层级。

## 校验（Validation）

| # | 检查 | 通过标准 |
| --- | --- | --- |
| 1 | 必填字段 | 契约每个键都有值；数组为空时视为完成 |
| 2 | 占位符 | 成稿不含 `⟦…⟧`，锁定片段各出现一次 |
| 3 | 数值与单位 | 数字、单位、P 值、样本数逐字保留 |
| 4 | 引用与图表 | `[n]`、`Fig. 1a`、`Table 2` 原位保留 |
| 5 | 情态与因果 | 档位不跨级；相关不写成因果 |
| 6 | 否定、范围、比较 | 限定词不丢；比较方向不反转 |
| 7 | 术语 | 同一概念全文一形；缩写首现合规 |
| 8 | 可追溯 | 每条改动有原文、改文、类型、理由 |

`verification.checks` 记录 14 类不变量的 `checked_units`、`failures`、`result`；`selfcheck.json` 的 `errors` 必须为空才算 `status=complete`。

## 失败模式

| 症状 | 原因 | 动作 |
| --- | --- | --- |
| `no manuscript payload found` | 材料路径没被识别 | 用 `--case` 指向稿件；确认 `materials` 相对 case.json |
| `placeholder left in manuscript` | 改写漏抄占位符 | 从 `masked.json` 复制原文，逐个放回 |
| `NUM new numbers` | 补写了原文没有的数字 | 删除；数字只能来自占位符 |
| `HEDGE before=[1] after=[3]` | 动词升级 | 换回同档表达 |
| `OVER_EDIT` | 改动超预算 | 改为局部替换或拆分句 |
| 契约字段缺失 | 键名或层级不符 | 对照 `output_contract` 补键；空数组不算缺失 |
| PDF 读不出文字 | 扫描件无文本层 | 记 `status=partial`，在 `uncertainties` 说明 |
| 自检失败 | 上表任一未过 | 修正后重跑；两轮仍失败则回滚并记录 |

## 级别与预算

| 级别 | 动作 | 预算（归一化编辑距离） |
| --- | --- | --- |
| L0 | 不动 | 0 |
| L1 | 拼写、语法、标点、主谓一致、冠词 | ≤0.15 |
| L2 | 清晰度、简洁、搭配、连贯 | ≤0.45 |
| L3 | 句内重排、拆长句、段内衔接 | ≤0.65 |

任务指定强度时以任务为准；规则外改动用 `override=true`，预算 0.25。

## 必须保持

数值与单位；引用与图表指针的位置；情态档位（`may`→`suggest`→`show`→`demonstrate`→`prove`）；因果强度（相关≠因果）；否定与范围；比较方向；科研实体名；研究状态（计划/示例不能写成已完成）。

## 预算

平台：64 次模型请求、900 秒、单次回复 16384 tokens。默认路径零模型请求，秒级完成；模型接手时按章节分批，每批 ≤20 单元，`>8 000` 词降级处理并在 `status` 声明。

## 最小示例（合成，仅示意接口）

```bash
mkdir -p /tmp/demo
printf '%s\n' 'Graphene oxide membranes was prepared. The flux reached 92.4% at 1 bar.' > /tmp/demo/manuscript.md
printf '%s\n' '{"case_id": "DEMO-1", "materials": ["manuscript.md"]}' > /tmp/demo/case.json
python3 "$SKILL_DIR/scripts/run_all.py" --case /tmp/demo/case.json --work /tmp/demo/work --publish /tmp/demo/out
```

示意输出（非真实案例）：`manuscript.md` 为 `Graphene oxide membranes were prepared. The flux reached 92.4% at 1 bar.`；`changes.csv` 一行，类型 `grammar_agreement`，规则 `SVA-PLURAL`；`selfcheck.json` 的 `status` 为 `pass`。

## 工具与资源

| 文件 | 用途 |
| --- | --- |
| `scripts/run_all.py` | 单进程编排（默认含 autofix） |
| `scripts/extract.py` | 多格式读取（DOCX/PDF/LaTeX/表格） |
| `scripts/autofix.py` | 确定性修正，生成 `edits.json` |
| `scripts/report.py` | `qa_report.md` |
| `references/conservation-rules.md` | 守恒判定细则 |
| `references/hedge-ladder.md` | 情态与因果档位 |
| `references/method.md` | 设计取舍与作者侧对照口径 |
| `resources/*.json` | 词表（hedge/causal/register） |

## 边界

规则诊断覆盖有限（注入错误召回约一半），抓不到纯语义逻辑跳跃；情态词表上下文无关，可能保守回滚；表格、图注、参考文献不进入润色范围；不判断科学结论是否正确。

## 版本

`3.0.0`。相对 v2：默认自主完成（`autofix`），模型可覆盖；契约数组空集不再误判；`evidence[]` 带原文/改文/规则；`qa_report.md`；DOCX/PDF/LaTeX 读取。维护：改脚本后跑 `tests/run_tests.py` 并做一次端到端，确认 `selfcheck.status=pass`。
