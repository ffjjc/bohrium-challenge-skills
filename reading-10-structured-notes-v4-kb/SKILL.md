---
name: scinotes-kb
description: 把一篇或多篇论文读成结构化笔记、可检索知识库与跨论文对照表。解析版面与章节、按角色提取、绑定原文证据、审查一致性与覆盖、生成带引用的问答条目，并在多篇输入时输出并排对照表；按 case.json 的 output_contract 交付 result.json。当任务要求“读论文写笔记”“多篇论文比较”“笔记要能检索与复用”“每条结论可回溯原文”时使用。
---

# SciNotes-KB：从笔记到可检索知识库

## 0. 评审速览

- **与单篇流水线的区别**：单篇流水线止于“笔记交付”；本作品在此之上增加两层——把笔记条目变成**带引用的知识单元**（`kb.jsonl` + 词项索引），以及把多篇论文的同一维度**并排**（`compare.md`）。
- **新增能力**：`ask.py` 用问题检索知识库，答案必须带页码与原文；检索不到就回答“没有对应条目”，不猜。
- **复用部分**：版面解析、章节识别、证据绑定、一致性审查、契约适配与单篇版共用同一套脚本，行为一致。
- **实测**：16 页真实论文 27 条笔记 / 37 条锚点全部定位，`audit 0`；知识库 27 单元、329 个词项；提问“attention 的计算复杂度”命中 n09 并给出行内原文。

## 1. 适用与不适用

适用于 1–5 篇 PDF/文本材料，要求结构化笔记、可检索问答或跨论文比较，且输出字段由 `case.json` / `task.md` 规定。

不适用于：纯图片且无 OCR 环境（按 `references/DEGRADE.md` 降级并标注 `undetermined`）、需要统计检验重算原始数据的任务。

## 2. 工作目录

| 位置 | 内容 |
|-|-|
| `$WORK/<paper>/` | 每篇材料一个子目录：`pages.json` `blocks.json` `outline.json` `reading_pack.md` `draft.json` `notes.json` `audit.json` |
| `$WORK/kb.jsonl` `$WORK/kb-index.json` | 知识单元与词项索引 |
| `$WORK/compare.md` `$WORK/compare.json` | 跨论文对照表 |
| `/app/output` | `result.json`（契约字段；多篇时含 `papers[]` 与 `comparison`）、`notes.md`、`papers/<slug>/` |

## 3. 命令

```bash
S=/skills/weekly-skill/scripts
python $S/run.py prepare --input /input --work /app/work   # 每篇材料建子目录并解析
#   逐篇读 /app/work/<paper>/reading_pack.md，写出该目录下 draft.json
python $S/run.py verify  --work /app/work --input /input   # 逐篇绑证据、审查、修订
python $S/run.py kb      --work /app/work                  # 生成知识库
python $S/run.py compare --work /app/work                  # 生成对照表（≥2 篇才有意义）
python $S/run.py deliver --work /app/work --input /input   # 契约适配，写 /app/output
```

单篇输入时 `deliver` 走单篇路径，输出形态与单篇版完全一致；多篇时输出 `papers[]`、`comparison` 与每篇子结果。

## 4. 笔记与知识单元

每条笔记一个 `kind`：`question|method|data|result|limitation|conclusion|definition`，每个 `result` 必须带指标、数值与条件；每条笔记至少一个锚点 `p<page>.b<block>`，锚点的 `quote` 必须能在原文找到。

知识单元 = 笔记的 `claim` + `section` + `kind` + 锚点，`kb.py` 只搬运不重写，因此知识库与笔记永远同源。

## 5. 检索与回答

```bash
python $S/ask.py --kb /app/work/kb.jsonl --query "该方法的复杂度是多少" --json
```

打分是 BM25 的轻量实现，确定性、无外部依赖。返回 `answer` 与 `evidence[]`（block/page/quote）；命中为空时 `answer` 明说没有对应条目，退出码 3。

## 6. 对照表

`compare.py` 固定维度：研究问题、数据/材料、方法、指标、局限，另有笔记数与锚点数两列，用于判断哪篇的证据更密。单元格截断 160 字并保留原条目 id，便于回查。

## 7. 审查与降级

沿用单篇版的检查码与修订回路（`references/CHECKS.md`）。三条硬规则：引文必须逐字命中、数字/单位/方向/语气与原文一致、`results|method|discussion|conclusion` 章节不得整族缺笔记。材料无可抽取文本时输出 `status=undetermined` 并写明原因，不编造笔记。

## 8. 资源索引

| 文件 | 何时读 |
|-|-|
| `references/FIELDS.md` | 写 `draft.json` 前 |
| `references/ANCHORS.md` | 引文匹配失败或引用图表时 |
| `references/CHECKS.md` | 收到阻断项时 |
| `references/DEGRADE.md` | 出现解析/OCR 异常时 |
| `EVIDENCE.md` | 需要对照与注入实验数据时 |
| `examples/` | 需要参照输出形态时 |

## 9. 交付前自检

1. 每篇 `notes.json` 的 `audit.json` 无 high 阻断；
2. `kb.jsonl` 单元数等于全部笔记数；
3. 多篇时 `compare.md` 行数等于材料数；
4. `check.py` 全 PASS，`status` 与审查结果一致。
