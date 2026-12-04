# draft.json 字段规范

`draft.json` 是流水线中唯一由模型自由写作文本的文件。其余文件（`pages/blocks/outline/notes/audit/output`）均由脚本生成。字段写错会导致 `evidence.py` 或 `audit.py` 报错，因此先读本页再动笔。

## 1. 顶层结构

| 字段 | 类型 | 必填 | 说明 |
|-|-|-|-|
| `case_id` | str | 是 | 与 `case.json` 的 `case_id`（或 `id`）一致；无 case 时自拟并在 `uncertainty` 说明 |
| `paper` | obj | 是 | `title, authors, year, venue, doi`；未知留空字符串并写入 `uncertainty` |
| `notes` | list | 是 | 主张列表，见第 2 节 |
| `card` | obj | 是 | 结构化笔记卡，见第 3 节 |
| `answers` | list | 否 | 针对任务问题（`case.json` 的 `task/question`）的问答，见第 4 节 |
| `uncertainty` | list[str] | 是 | 不确定项、未报告项、抽取风险 |
| `output` | obj | 否 | 契约字段的显式覆盖值（键=契约字段名），优先级最高 |

## 2. notes 条目

| 字段 | 类型 | 必填 | 规则 |
|-|-|-|-|
| `id` | str | 是 | `n1,n2…`，唯一 |
| `section` | str | 是 | `outline.json` 中的章节 id（如 `s7`）；必须与锚点所在 block 的章节一致，否则报 `E_ATTR` |
| `kind` | str | 否 | `claim/method/result/background/limitation`，默认 `claim` |
| `claim` | str | 是 | 一句话结论，中文陈述句，不加“本文”之外的修辞；数字用阿拉伯数字并与原文格式一致 |
| `detail` | str | 否 | 补充说明，不得引入新事实 |
| `state` | str | 是 | 见第 5 节 |
| `reason` | str | 条件 | 非 `reported` 必填 |
| `conditions` | list[str] | 否 | 数据集、设置、规模等限定条件，逐条短句 |
| `numbers` | list[number] | 否 | 主张中出现的数值（原样数字）。声明而未在引文中出现的数值会报 `E_NUM_UNQUOTED` |
| `terms` | list[str] | 否 | 关键术语（原文用词），用于检索与交叉比较 |
| `evidence` | list[obj] | 是 | 至少一条，见 `ANCHORS.md` |

一条笔记只表达一个可核对的主张。把“模型结构 + 训练细节 + 结果”写在同一条里，会导致数字与引文无法一一对应。

## 3. card 笔记卡

| 字段 | 类型 | 说明 |
|-|-|-|
| `question` | str | 论文要回答的问题；若 `case.json` 给了任务问题，二者都写进 `answers` |
| `data` | str | 数据来源、规模、划分、预处理 |
| `method` | str | 方法要点与关键超参（层数、维度、优化器、正则） |
| `metrics` | str | 评价指标及其含义 |
| `results` | list[obj] | 每项 `{metric, value, condition, evidence}`；`value` 用字符串以保留“优于X”“not_reported” |
| `premises` | list[str] | 前提与假设（作者明示或方法隐含） |
| `conclusion` | str | 结论，强度与原文一致 |
| `contributions` | list[str] | 作者主张的贡献，逐条 |
| `limitations` | list[str] | 局限；每条标注 `reported`/`author_interpretation`/`agent_inference` |
| `reproducibility` | str | 可复现性：给出的超参、代码/数据可得性、缺失项 |

八个必填字段（`question/data/method/metrics/results/limitations/conclusion/contributions`）任一为空即报 `E_CARD`（high）。确实不存在的内容写 `not_reported`，不要留空。

## 4. answers 条目

```json
{"question": "任务问题原文", "answer": "用 2–4 句回答，含关键数字与条件",
 "evidence": [{"block": "p6.b13", "quote": "原文子串"}]}
```

回答必须由 `notes` 中的证据支撑；`answers` 的锚点会一并写入 `result.json` 的 `evidence`。

## 5. 状态词表

| state | 含义 | 判定线索 |
|-|-|-|
| `reported` | 原文直接陈述的事实或结果 | 有含该事实的原句 |
| `author_interpretation` | 作者的解释、推测、动机说明 | `may/might/suggest/we believe/可能/我们认为` |
| `agent_inference` | 本次阅读的推断（含“论文未报告X”） | 原文无对应句，但可由多处事实推出 |
| `unknown` | 无法判断 | 抽取质量差或材料缺页 |

## 6. 章节角色与必填信息

`OUTLINE.json` 的 `role` 决定该章节该写什么，缺项不报错，但 `coverage.json` 会记录缺口。

| role | 必含信息 |
|-|-|
| `abstract` | objective, method, key_result, conclusion |
| `intro` | background, problem, gap, objective |
| `related` | prior_approaches, gap |
| `method` | principle, procedure, parameters, design |
| `data` | source, size, split, preprocessing |
| `results` | comparison, metric, value, condition, significance |
| `discussion` | interpretation, conditions, failure_cases, limitations |
| `conclusion` | contributions, significance, future_work |
| `limitation` | author_stated |

## 7. 数字与单位

- 抄写原文格式：`28.4 BLEU`、`3.5 days`、`8 P100 GPUs`、`1/4`、`17M`、`40K`。中文单位（如“天”）与原文单位（`days`）不一致会报 `E_UNIT`，因此保留原文单位词。
- 百分比、倍数、误差、显著性（`p < 0.05`）必须整句引用，不得只引数字。
- 派生量（如“约为基线的 1/4”）若无原句支撑，改写为定性表述或标 `agent_inference`。
