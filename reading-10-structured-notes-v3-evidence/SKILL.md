---
name: scinotes-pro
description: 从 PDF/文本型论文原材料生成可核对的结构化科研笔记与契约化 JSON 结果。覆盖版面与章节解析、按章节角色提取、分层总结、结论—证据绑定、确定性与语义一致性审查、风险驱动的局部修订，并按 case.json 的真实 output_contract 交付 result.json。当任务要求“读论文并写结构化笔记/文献总结”“每条结论必须有原文证据”“输出字段由 case.json 指定”，或在有限模型调用预算内完成文献阅读类评测时使用。
---

# SciNotes-Pro：证据约束的文献结构化笔记

## 0. 评审速览

- **做什么**：把一篇（或多篇）真实论文变成与章节对应、字段齐备、每条结论都能回到原文页码行号的结构化笔记，并按 `case.json` 的 `output_contract` 交付 `result.json`。
- **怎么分工**：脚本做抽取、章节识别、引文核对、数字/单位/方向/语气审查、契约适配；模型只做“读懂并写笔记”。能机器判定的不交给模型，需要理解的留审查清单和修订回路。
- **实测依据**（详见 `EVIDENCE.md`）：与同模型直接总结相比，关键信息覆盖 0.794→1.000、局限覆盖 0.333→1.000、主张带可定位证据 0→1.000；对 8 类注入事实错误的机器检出 116/120（0.967），合法改写误判 0/15；9 篇文档结构层 9/9 成功。
- **怎么跑**：`prepare → 写 draft.json → verify → deliver`，共四条命令，确定性阶段秒级完成，模型请求 2–4 次/案例。
- **失败时**：材料是扫描件或空文本时输出 `status=undetermined` 并写明原因，绝不编造笔记；缺 `pdftotext` 时按 `FALLBACK.md` 走纯模型流程。

本 Skill 把一次文献阅读任务拆成可执行、可复核的流水线：脚本负责版面、检索、核对与契约适配，模型只负责读懂与写作。凡是能由脚本判定的（引文是否真在原文、数字是否一致、章节是否遗漏、字段是否齐全）都不交给模型判断；凡是需要理解的（这句结论是否被原文支持、语气是否过强）都留有明确的审查清单与修订回路。

## 1. 触发条件与不适用情形

适用于：给定 1–5 篇 PDF/文本材料，要求产出结构化笔记、文献总结、带证据的问答，且输出字段由 `case.json`、`task.md` 或评测契约规定。
不适用于：只需要翻译、只需要摘要式复述而不要求证据、或材料是纯图片且没有 OCR 后端（此时见第 11 节）。

## 2. 交付物与工作目录

运行期固定两个目录，不要写到别处：

| 位置 | 内容 |
|-|-|
| `$WORK`（评测中为 `/app/work`） | 中间产物：`pages.json` `blocks.json` `outline.json` `reading_pack.md` `draft.json` `notes.json` `audit.json` `repair_brief.md` |
| `/app/output`（官方 Runtime contract 指定） | 交付物：`result.json`（契约要求的字段）、`notes.md`（人读笔记）、`contract_report.json`（字段映射与缺口）；写入后在工作目录留一份副本 |

`deliver` 默认先探测 `/app/output` 是否可写，可写就写在那里（官方要求的位置），否则退回 `$WORK/output`；也可用 `--out DIR` 显式指定。两种情况都会在工作目录保留副本，便于复核。

## 3. 最短路径：四条命令

```bash
S=/skills/weekly-skill/scripts          # 本 Skill 的 scripts 目录（python3 亦可）
python $S/run.py prepare --input /input --work /app/work     # 解析+章节+阅读材料包
#   读 /app/work/reading_pack.md，写出 /app/work/draft.json（唯一需要模型写作的一步）
python $S/run.py verify  --work /app/work --input /input     # 绑证据+审查+自动修订
#   若提示 repair_brief.md，按提示只改被点名的笔记，再跑一次 verify
python $S/run.py deliver --work /app/work --input /input     # 契约适配+交付自检（写 /app/output）
```

预算：`prepare` 与 `verify`/`deliver` 不需要模型调用；一次正常案例的模型请求为 2–4 次（读材料包 1–2 次、写 draft 1 次、按 brief 修订 0–1 次）。若 `verify` 两次仍报阻断项，按第 9 节停止并降级，不要无限重试。

## 4. 输入形式与契约发现

- 材料：`case.json` 中 `materials/files/documents/papers/attachments` 指向的 PDF 或文本；没有 `case.json` 时扫描 `--input` 目录下全部 `.pdf/.txt/.md`。`task.md`、`README.md` 视为说明而非材料。
- 契约：`contract.py` 递归查找 `output_contract`、`required_fields`、`output_schema`、`result_schema`、`fields`、`expected_output` 等键，按“最具体者优先”选取，支持 JSON Schema（含 `additionalProperties:false` 的严格模式）、字段列表、字段说明三种形态。**不得硬编码本机样例字段名**；契约缺失时才退化为默认结构（`case_id/answer/evidence/status/uncertainty/card`），并在 `contract_report.json` 记录 `contract_source: none`。
- 题目：`task`、`description`、`prompt`、`question` 字段中的问题写进 `card.question` 与 `answers`，笔记的“相关性”一节回答它。

## 5. 执行流程与各阶段产物

| 阶段 | 命令 | 产物 | 判定 |
|-|-|-|-|
| L0 能力探测 | `capabilities.py` | `capabilities.json` | 有无 `pdftotext`/OCR，决定 full/fallback |
| L1 抽取 | `extract.py` | `pages.json` | 每页行数、字符数、断词与 Unicode 归一 |
| L2 版面 | `layout.py` | `blocks.json` | 双栏检测、跨栏行、页眉页脚去除、段落与图表标题 |
| L3 结构 | `outline.py` | `outline.json` | 章节树、角色、层级、空章节与编号异常 |
| L4 覆盖 | `coverage.py --stage plan` | `reading_pack.md` `coverage.json` | 按角色给出候选段落与覆盖目标 |
| L5 写作 | 模型读材料包 | `draft.json` | 唯一自由文本环节 |
| L6 绑定 | `evidence.py` | `notes.json` `index.json` | 引文精确匹配率应为 100% |
| L7 审查 | `audit.py` | `audit.json` `review_checklist.md` | 阻断项=0 才能声明 success |
| L8 修订 | `repair.py` | `repairs.json` `repair_brief.md` | 自动修可修项，其余交模型 |
| L9 交付 | `contract.py`、`check.py` | `output/*` | 14 项自检全 PASS |

## 6. 章节覆盖策略（不强行套 IMRaD）

- 章节由标题形态判定：`1 / 1.1 / 1.1.1`、“Chapter N”、`一、`、全大写、以及 Abstract/Introduction/Methods/Results/Discussion/Conclusion/References 等标准词。图注、表格行、页码、面板标号（`(A)`）不视为标题。
- 角色按标题词表判定，缺失时按结构继承：子章节继承父章节角色；父章节按多数子章节角色反推。角色集合：`abstract/intro/related/method/data/results/discussion/conclusion/limitation/appendix/references/unknown`。
- 每个角色有必填信息模板（见 `references/FIELDS.md`）。覆盖账本逐章节记录“有笔记/无笔记”，`results|method|discussion|conclusion` 且正文超过 400 字符而整族无笔记时，报 `E_COVERAGE`。
- 原文没有的章节不得虚构；作者确实未报告的内容写 `not_reported` 并进入 `uncertainty`，不得用常识补全。

## 7. 证据管理

- 锚点结构：`{source, block, page, lines, section, quote, verbatim, match, verified, type}`。`block` 形如 `p3.b4`（第 3 页阅读顺序第 4 块），多材料时前缀 `m2:`。
- `quote` 必须是原文子串（仅允许空白、大小写、连字符、引号的归一差异）。`evidence.py` 用精确包含判定；失败后做滑窗相似度匹配，≥0.90 记 `fuzzy` 并回填 `verbatim` 真实片段；仍失败则计入 `evidence_errors`，笔记标 `verified:false`。
- 每条主张 1–3 条锚点；数字、显著性、条件优先引用含该数字的句子，不得跨块拼接。
- 反向可追溯：`index.json` 记录每个 block 被哪些笔记引用，并列出“结果章节中含数字但无人引用”的 block，供补写或声明未覆盖。
- 状态词表：`reported`（原文陈述）、`author_interpretation`（作者解释/推测）、`agent_inference`（本次阅读的推断）、`unknown`。非 `reported` 必须写 `reason`。

## 8. 一致性检查方法

机器检查（`audit.py`，全部可复现）：数字缺失/单位不符/未引数字、方向相反、否定翻转、语气升级、相关当因果、假设当事实、显著性不符、章节归属错误、重复笔记、同事实数值冲突、缺证据、缺章节覆盖、卡片缺字段。
语义检查（模型，按 `review_checklist.md` 逐条）：引文是否支持该主张（yes/no）、主张是否多说了原文没有的内容（yes/no）、语气与条件是否保留（yes/no）。
判定顺序：先机器后语义；机器阻断项未清零不得进入交付。检查码与修订指引见 `references/CHECKS.md`。

## 9. 局部修订与停止条件

- 只改被点名的部分：`repair.py` 对 `E_ATTR`（章节归属）、`E_NUM_UNQUOTED`（未引用的声明数字）、`E_UNIT`（单位与原文不符）、`E_DUP`（重复笔记）做自动修复，其余写入 `repair_brief.md` 交模型定点修改。
- 修订预算：`--max-rounds 2`、`--max-items 8`（默认）。每轮记录于 `repairs.json`（轮次、修复项、停止原因）。
- 停止条件：阻断项=0；或已达最大轮次；或剩余问题无法从原文修复（引文根本不存在、原文未报告该数据）。后两种情况下把未解决问题写入 `uncertainty`，`status` 置 `partial` 或 `undetermined`。
- 反例禁忌：不得通过删掉证据来“通过”检查；不得把 `state` 一律改为 `agent_inference` 规避审查；不得改写引文使其匹配自己的句子。

## 10. 输出适配

- `result.json` 只写契约要求的字段，外加契约未覆盖时仍需保留的五项内容：`case_id`、主结果、`evidence`、`status`、`uncertainty`。严格模式（`additionalProperties:false`）下把附加信息并入已有字段，不得新增键。
- 字段名映射：`summary/answer/conclusion/main_result` → 主结果；`structured_notes/notes/items` → 笔记数组；`evidence/citations/anchors` → 锚点数组；`uncertainty/limitations/caveats` → 不确定项；`paper/metadata` → 元信息；`card` → 笔记卡。
- `status` 取值：`success`（阻断项为 0 且卡片完整）、`partial`（有未验证结论或缺口）、`undetermined`（材料不可读或关键信息缺失）、`refused`（任务超出材料范围）。`check.py` 会核对 `status` 与 `audit.json` 是否一致。

## 11. 异常降级

| 现象 | 判定 | 处理 |
|-|-|-|
| 无 `pdftotext` | `capabilities.json` 显示 `has_pdftext:false` | 走 `FALLBACK.md`，用 OCR 工具或模型直读页面图像，笔记中标注 `text_source: ocr` |
| 扫描件/无文本层 | 页面字符数 < 120 | 同上；OCR 文本需在 `uncertainty` 标注“字符识别可能出错” |
| 双栏被误判 | `blocks.json` 出现长句被截断或左右交错 | 用 `layout.py --max-block-chars` 调整，或改单栏模式；`outline.json` 的 `warnings` 会提示 |
| 缺页/乱序 | 章节编号跳号或页码不连续 | 在 `uncertainty` 声明缺页；不跨缺页推断结论 |
| 表格数值无法定位 | 单元格以文本流形式出现 | 只引用正文句子中的数字；表格值仅在 `card.results` 标注 `from_table:true` 并说明未逐格核对 |
| 无 `case.json` | `capabilities.json` 中 `case_json:false` | 使用默认结构交付，并在 `contract_report.json` 记录 `contract_source: none` |
| 多材料 | `blocks.json` 的 block 带 `m1:`/`m2:` 前缀 | 笔记 `source` 字段区分来源；跨材料比较需在笔记中声明可比性前提 |
| 超长文档 | 材料包超过预算（默认 45000 字符） | `coverage.py --budget` 压缩低优先章节，只保留摘要、结果、方法、结论 |

## 12. 最小可执行示例

```json
{
  "case_id": "demo-1",
  "notes": [
    {"id": "n1", "section": "s2", "kind": "claim", "state": "reported",
     "claim": "模型在 WMT 2014 EN-DE 上取得 28.4 BLEU",
     "numbers": [28.4],
     "evidence": [{"block": "p1.b7",
       "quote": "Our model achieves 28.4 BLEU on the WMT 2014 Englishto-German translation task"}]}
  ],
  "card": {"question": "纯注意力架构能否超过循环模型？", "method": "编码器—解码器 + 多头自注意力",
           "data": "WMT 2014", "metrics": "BLEU", "results": [{"metric": "BLEU (EN-DE)", "value": "28.4"}],
           "conclusion": "在两个翻译任务上刷新单模型最好成绩", "contributions": ["纯注意力架构"],
           "limitations": ["未报告多次运行的方差"]}
}
```

把该文件作为 `$WORK/draft.json` 放入后执行 `verify` 与 `deliver`，预期 `audit.json` 阻断项为 0、`check.py` 输出 14/14 PASS。完整示例见 `examples/example-draft.json` 与 `examples/expected-result.json`。

## 13. 资源索引（按需加载）

| 文件 | 何时读 |
|-|-|
| `references/FIELDS.md` | 写 `draft.json` 前：字段定义、角色模板、状态词表 |
| `references/ANCHORS.md` | 引文匹配失败或需要引用图表时 |
| `references/CHECKS.md` | 收到 `audit.json` 阻断项时：每个检查码的含义与修法 |
| `references/DEGRADE.md` | 出现第 11 节任一现象时 |
| `FALLBACK.md` | 脚本无法运行时的纯模型流程 |
| `examples/` | 需要参照真实输出形态时 |
| `EVIDENCE.md` | 需要了解对照实验、注入实验与降级实测数据时（供评审复核） |

## 14. 交付前自检

1. `check.py` 全 PASS；`status` 与 `audit.json` 一致。
2. 每条 `reported` 主张都有 `verified:true` 的锚点。
3. 数字、单位、条件、基线均来自被引句子；没有跨句拼接的数字。
4. `results|method|discussion|conclusion` 章节均有笔记或已在 `uncertainty` 说明原因。
5. 非 `reported` 状态都有 `reason`。
6. `card` 八个字段非空，缺失项写 `not_reported`。
7. `notes.md` 可直接阅读，结论—证据表页码正确。
8. 未把表格单元值当作正文数值、未把作者推测写成已证事实。
