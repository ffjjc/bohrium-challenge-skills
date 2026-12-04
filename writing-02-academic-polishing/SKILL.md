---
name: sci-polish-pro
description: 对科研稿件做可核验的学术语言润色（英文或中文），在保留数值、单位、引用、公式、情态、因果强度与比较方向的前提下，产出成稿、逐条修改记录、术语表、保真核对表与质量报告。当任务要求润色、改写、语言编辑论文摘要/方法/结果/讨论/引言，或要求在限定段落内改进表达并逐条说明修改理由时使用。
---

# SciPolish-Pro

把一份真实科研稿件变成可直接使用的润色稿，并且每一处改动都能被第三方复核。脚本负责切分、诊断、锁定、校验、装配与自检；模型只负责判断和改写。设计目标是"没改坏"优先于"改得多"：宁可少改，也不让数值、限定强度或因果方向在润色中漂移。

## 何时使用

- 任务是润色、改写、语言编辑或学术表达改进，输入是科研文本（摘要、方法、结果、讨论、引言、基金段落、审稿回复）。
- 需要交付"成稿 + 逐条修改说明 + 保真核对"，而不是一段写作建议或整段重写。
- 输入可能是 `case.json` + `task.md`，也可能是 `/input/materials/` 下的 Markdown、纯文本、LaTeX、DOCX、PDF 或表格。

不适用：从零撰写论文、编造数据、把中文稿译成英文（翻译任务）、判断科学结论是否正确、审稿意见撰写。

## 快速开始

```bash
export SKILL_DIR=/skills/weekly-skill
export WORK=/app/work

# 1) 准备：读输入、切分、诊断、分级、锁定
python3 "$SKILL_DIR/scripts/run_all.py" --case /input/case.json --task /input/task.md --work "$WORK"

# 2) 改写：读 editing_brief.md，把结果写入 $WORK/edits.json

# 3) 校验、装配、报告、自检（同一命令，存在 edits.json 时自动继续）
python3 "$SKILL_DIR/scripts/run_all.py" --case /input/case.json --task /input/task.md \
  --work "$WORK" --publish /app/output
```

`/app/output` 存在时脚本会自动把交付文件复制过去，无需显式 `--publish`。

## 输入

| 位置 | 内容 | 处理 |
| --- | --- | --- |
| `/input/case.json` | 案例编号、任务说明、材料列表、`output_contract` | 解析；`materials` 中的相对路径按 case.json 所在目录解析 |
| `/input/task.md` | 任务口径：改哪里、改到什么程度、输出哪些字段 | 抽取语言、体裁、强度、范围与契约 |
| `/input/materials/` | 稿件与参考资料 | 取最长的一份为待润色稿，其余作为事实底稿 |
| 其他 | 单文件直接传 `--case <稿件>` | 按扩展名读取 |

支持格式：`.md` `.markdown` `.txt`（直接读取，含 GB18030 回退）、`.tex` `.latex`（去导言区与命令）、`.docx`（从 zip 内 `word/document.xml` 提取段落）、`.pdf`（优先 `pdftotext -layout`，其次 `pypdf`）、`.json`、`.tsv` `.csv`（渲染为对齐表格）。PDF 无文本层（扫描件）时明确报 `status=partial`，不编造内容。

## 输出

| 文件 | 内容 | 用途 |
| --- | --- | --- |
| `manuscript.md` | 润色后的完整文本 | 主交付物，可直接编辑 |
| `changes.csv` | 逐条修改：单元、位置、级别、类型、原文、改文、理由、校验结果 | 复核"该不该改" |
| `fidelity_checklist.md` | 保真核对表：每类不变量在哪些单元上检查过 | 证明没改坏 |
| `glossary.tsv` | 术语表：源词、译词、缩写、出处、备注 | 全篇一致性 |
| `ledger.json` | 机器可读全记录（单元、改动、检查、回滚、覆盖） | 二次处理与审计 |
| `result.json` | 按案例 `output_contract` 装配的结构化结果 | 平台读取 |
| `qa_report.md` | 人读质量报告：统计、逐条改动、回滚项、待确认项 | 给评审与作者 |
| `selfcheck.json` | 交付自检：文件齐备、哈希、错误与警告 | 运行状态 |

`result.json` 的装配规则：镜像契约的键名与嵌套；`case_id`、正文、`changes`、`glossary`、`verification`、`evidence`、`status`、`uncertainties` 按语义填入；契约把 `changes` 定义为对象数组时，逐条映射 `before`/`after`/`reason`/`type`/`level` 等字段，而不是只放一条。

## 工作流

### 第一步：准备（脚本，秒级）

```bash
python3 "$SKILL_DIR/scripts/run_all.py" --case /input/case.json --task /input/task.md --work "$WORK"
```

产出 `spec.json`（编号、语言、体裁、强度、范围、术语表、契约）、`units.json`（含绝对偏移、章节、可否编辑）、`diagnosis.json`（规则诊断）、`plan.json`（L0–L3 与预算）、`masked.json`（占位符文本与锁定表）、`editing_brief.md`（模型要读的唯一入口）。

### 第二步：改写（模型）

1. 只读 `editing_brief.md`，不要读整份 `masked.json`。
2. 只为 `level` 非 L0 的单元写整句改写，按 `budget` 控制幅度。
3. 写入 `$WORK/edits.json`：

```json
{"case_id": "F01",
 "edits": [
   {"unit_id": "abstract-004", "level": "L1",
    "after": "The expression level of HIF-1α was significantly increased (P < ⟦N1⟧).",
    "ops": [{"type": "grammar_agreement", "before": "level ... were", "after": "level ... was",
             "reason": "主语中心词为单数，谓语用 was", "rule_id": "SVA-SINGULAR"}]}]}
```

4. 遇到"原文主张过强但不应由润色者改写"的句子（`proves`、把相关写成因果、把有限样本说成普遍结论），保留原句并写入 `flags.json`，由 `uncertainties` 交付。

### 第三步：校验与装配（脚本）

`run_all.py` 在检测到 `edits.json` 后依次执行 verify → compose → assemble → report → selfcheck，并写出全部交付文件。也可分步调用同名脚本。

### 第四步：按校验结果修补（最多两轮）

`verdicts.json` 中 `rollback` 的单元已自动恢复原文，不要再次提交同样的改写。按 `violations[].detail` 修正后重跑第二步。

| 违规 | 含义 | 处理 |
| --- | --- | --- |
| `NUM` `UNIT` `CIT` `XREF` `FORM` | 占位符缺失、重复，或新增了数字/引用/公式 | 检查占位符，不要补写数值 |
| `HEDGE` `CAUS` | 情态或因果强度变了 | 换回同强度表达（`references/hedge-ladder.md`） |
| `NEG` `SCOPE` `QUANT` `COMP` `ENTITY` | 否定、范围、量词、比较方向、实体名变了 | 恢复原限定词或原名 |
| `OVER_EDIT` | 改动幅度超过预算 | 缩短改动，改为局部替换 |
| `UNEXPLAINED` | `ops` 未覆盖实质改动或缺少理由 | 一条 `ops` 对应一处实质改动 |

两轮后仍有 `rollback`：保留原文，在 `flags.json` 记录原因。不得为"看起来改得多"绕过校验。

## 编辑级别与预算

| 级别 | 允许的动作 | 预算（归一化编辑距离） |
| --- | --- | --- |
| L0 | 不动 | 0 |
| L1 | 拼写、语法、标点、主谓一致、时态、冠词 | ≤0.15 |
| L2 | 在 L1 基础上改善清晰度、简洁性、搭配、连贯 | ≤0.45 |
| L3 | 在 L2 基础上重排句内信息、拆分长句、调整段内衔接 | ≤0.65 |

任务指定强度时以任务为准。`override=true` 的规则外改动预算 0.25；超过单元数 20% 时 `selfcheck` 给出警告。

## 必须保持

- 数值、单位、量级、样本数、P 值、置信区间：逐字保留，只允许不改变事实的排版性调整。
- 引用与图表指针的位置：`[3]` 不能挪到另一个主张上，`Fig. 1a` 不能变成 `Fig. 1b`。
- 情态强度：`may/might`（0）→ `suggest/indicate`（1）→ `show/observe`（2）→ `demonstrate/confirm`（3）→ `prove`（4）。同级可换，跨级不行。
- 因果强度：`associated with`（相关）不能改成 `cause/lead to`（因果），反向也不行。
- 否定与范围：`not`、`no`、`only`、`in mice`、`at 4 °C`、`in vitro` 不能丢；不得新增 `any/all/every` 之类普遍化限定。
- 比较方向：`above/below`、`higher/lower`、`increase/decrease` 不能反转；`exceeds` 与 `is higher than` 同向可互换。
- 科研实体：材料、细胞系、软件、模型、基因、化合物名称不能替换成近形词。
- 研究状态：计划、示例、解释不能写成已完成的研究；有限样本不能扩大为普遍结论。

## 禁止

- 增加原文没有的数据、实验、引用或机制解释。
- 用同义词替换专业概念而不走术语表。
- 把"提示"升级为"证明"，或删掉"可能"变成断言。
- 为流畅删除限定条件、对照组或统计量。
- 为改而改：原文已清晰准确时保留。

## 术语

- 首次出现给全称与缩写：`hypoxia-inducible factor 1α (HIF-1α)`；其后统一用缩写。
- 全文一名一形：`expression level` / `expression abundance`、`敲低` / `敲降` 只能选一个，写入 `glossary.tsv`。
- 英式/美式拼写按原文统一。
- 案例给定术语表优先于文中自洽定义，冲突写入 `uncertainties`，不自动裁决。

## 预算与分批

平台预算：单次运行 64 次模型请求、900 秒、单次回复 16384 tokens。

| 稿件规模 | 请求数 | 做法 |
| --- | --- | --- |
| ≤400 词 | ≤3 | 一次改写全部待处理单元 |
| 400–2 000 词 | 3–6 | 按章节分批，每批 ≤20 单元 |
| 2 000–8 000 词 | 6–18 | 每批 20 单元；只对 L2 及以上送模型，L1 走规则 |
| >8 000 词 | 降级 | 只改摘要、结论与 L2 以上单元，并在 `status` 与 `uncertainties` 写明 |

`run_all.py` 输出的 `estimated_batches` 是下界。时间不足时先保证 `manuscript.md` 与 `result.json` 完整，再优化——部分交付优于空交付。

## 异常处理

| 情况 | 处理 |
| --- | --- |
| `case.json` 缺失或无法解析 | 用 `--case` 指向稿件文件；正文来自附件或 `materials/` |
| 找不到正文 | `ingest.py` 返回 1，`status=failed`，不编造 |
| PDF 无文本层 | `status=partial`，在 `uncertainties` 说明需要 OCR 或人工录入 |
| 编码损坏 | 三级解码后仍含替换字符时逐单元标注，`status=partial` |
| 契约字段不明 | 用五字段规范模式（`case_id`/`result`/`evidence`/`status`/`uncertainties`），并在 `uncertainties` 说明 |
| 术语冲突 | 不自动裁决，正文保持原样，写入 `uncertainties` |
| 超长文档 | 降级并声明，见上表 |
| 校验反复失败 | 两轮后回滚并记录，不绕过 |

## 可复核性

- 每个单元携带绝对偏移与章节标签，`changes.csv` 与 `qa_report.md` 同源，均来自 `ledger.json`。
- `selfcheck.json` 记录交付文件的字节数与 SHA-256，可核对发布前后是否一致。
- `fidelity_checklist.md` 列出每类不变量被检查的单元编号，便于抽查。
- 脚本零模型调用、零第三方依赖，`python3` 直接运行，运行时间在秒级。

## 最小示例（合成文本，仅示意接口）

输入（`case.json` 片段）：

```json
{"case_id": "DEMO-1", "text": "The expression level of HIF-1α were increased under 1% O2 (P < 0.05)."}
```

调用：

```bash
python3 "$SKILL_DIR/scripts/run_all.py" --case demo/case.json --work /tmp/demo
# 写 /tmp/demo/edits.json：
# {"case_id":"DEMO-1","edits":[{"unit_id":"body-001","level":"L1",
#  "after":"The expression level of HIF-1α was increased under ⟦N1⟧ (P < ⟦N2⟧).",
#  "ops":[{"type":"grammar_agreement","before":"level ... were","after":"level ... was",
#          "reason":"主语中心词为单数","rule_id":"SVA-SINGULAR"}]}]}
python3 "$SKILL_DIR/scripts/run_all.py" --case demo/case.json --work /tmp/demo
```

示意输出（节选，非真实案例结果）：`manuscript.md` 为 `The expression level of HIF-1α was increased under 1% O2 (P < 0.05).`；`changes.csv` 一行，类型 `grammar_agreement`；`selfcheck.json` 的 `status` 为 `pass`。

## 渐进式资源

| 文件 | 何时读 |
| --- | --- |
| `references/edit-taxonomy.md` | 判断缺陷类型与严重度 |
| `references/conservation-rules.md` | 不确定某处改动是否改变科学含义 |
| `references/hedge-ladder.md` | 处理情态、因果、统计表述 |
| `references/genre-profiles.md` | 需要章节特定风格 |
| `references/terminology.md` | 建立术语表、处理缩写与拼写 |
| `references/output-contract.md` | 装配 `result.json` 或契约异常 |
| `references/troubleshooting.md` | 校验失败、脚本报错、输出被回滚 |
| `references/method.md` | 了解设计取舍、对照方法与可复核证据 |
| `references/glossary-template.md` | 新建 `glossary.tsv` 时参照列定义 |
| `resources/*.json` | 脚本自动读取的词表，一般不需要人读 |

## 已知边界

- 规则诊断基于词表与正则：能抓拼写、一致性、冗余、语域、长句、术语漂移，抓不到纯语义层面的逻辑跳跃；后者由改写判断与 `references/conservation-rules.md` 兜底。
- 情态词表上下文无关：`remains to be established` 可能被读成"证实"级而触发回滚。这是保守失败，不会放过错误改动。
- 表格、图注、参考文献不进入润色范围；公式整块锁定。
- 不判断科学结论是否正确，只保证改写没有改变原有含义。
- PDF 提取依赖 `pdftotext` 或 `pypdf`；两者都不可用时明确降级，不猜测版面。

## 版本

`2.0.0`。变更：新增 DOCX/PDF/LaTeX/表格读取（`scripts/extract.py`）、人读质量报告（`scripts/report.py` → `qa_report.md`）、契约数组逐条映射；词表改为 JSON。维护：修改脚本后跑 `tests/run_tests.py`，并对样例跑一次端到端，确认 `selfcheck.status=pass`。
