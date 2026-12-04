# 检查码与修订指引

`audit.json` 的 `findings` 每项含 `code`、`severity`、`note`、`section`、`block`、`message`、`hint`，部分码附带结构化字段（`value`、`claim_unit`、`quote_units`、`quote_section`、`keeper`）供 `repair.py` 自动修复。严重度：`high`/`medium` 为阻断项，`low` 不阻断交付。

## 1. 数值与单位

| 码 | 严重度 | 触发条件 | 修法 |
|-|-|-|-|
| `E_NUM_MISSING` | high | 主张中的数值在全部引文中都不出现 | 改数字为原文值，或补引含该数字的句子；都做不到则删数字并降级 |
| `E_NUM_UNQUOTED` | medium | `numbers` 声明了引文中没有的数值 | 自动删除该声明；若数值确实重要，先补引文 |
| `E_UNIT` | medium | 同一数值的单位与原文不同（如 `3.5 hours` vs `3.5 days`） | 自动改回原文单位；单位词保留原文语言 |
| `E_CONFLICT` | medium/high | 两条笔记对同一说法给出不同数值；或 `card.results` 同一指标两个值 | 对照原文统一，或在 `conditions` 注明各自设置 |

## 2. 方向、否定与语气

| 码 | 严重度 | 触发条件 | 修法 |
|-|-|-|-|
| `E_POL` | high/medium | 主张的增减方向与引文相反，或否定相反 | 以引文为准改写主张 |
| `E_MODAL` | high | 主张语气强于引文 ≥2 级（`may<suggest<indicate<show<prove`） | 加限定词（“可能/在该设置下/作者认为”）或改引更强原句 |
| `E_HYPO` | medium | 引文是假设/推测，主张按事实陈述且 `state=reported` | 改 `state=author_interpretation` 并写 `reason` |
| `E_CAUSAL` | medium | 主张用因果词，引文只是相关 | 改为“与…相关/伴随”，或补引因果论证句 |
| `E_SIG` | medium/high | 主张声称显著但引文未报告；或引文报告“不显著”而主张未体现 | 删“显著”，或补引含 `p` 值/显著性的原句 |

## 3. 结构与覆盖

| 码 | 严重度 | 触发条件 | 修法 |
|-|-|-|-|
| `E_QUOTE` | high | 引文在该 block 中找不到 | 回到 `blocks.json` 复制原句，或换到真正包含该句的 block |
| `E_BLOCK` | high | 引用的 block id 不存在 | 改用真实 id |
| `E_NO_EVIDENCE` | high | 笔记没有任何可用锚点 | 补锚点，或改 `state=agent_inference` 并写 `reason` |
| `E_STATE` | high | `state` 不在词表内 | 改为四值之一 |
| `E_STATE_REASON` | high | 非 `reported` 但 `reason` 为空 | 写一句理由（作者解释/本文推断/未知原因） |
| `E_ATTR` | medium | 笔记章节与锚点章节不一致 | 自动移到锚点章节；确属交叉引用则在 `detail` 说明 |
| `E_DUP` | low | 两条主张几乎重复（Jaccard ≥0.85） | 自动删除后出现的一条 |
| `E_COVERAGE` | medium | `results/method/discussion/conclusion` 章节正文 >400 字符且整族无笔记 | 补一条该章节笔记；不覆盖则在 `uncertainty` 写明理由 |
| `E_CARD` | high/medium | 卡片必填字段为空，或 `results` 项缺 metric/value | 依笔记填写；确实没有写 `not_reported` |

## 4. 修订流程

```bash
python $S/repair.py --work $WORK --apply        # 自动修复 E_ATTR/E_UNIT/E_NUM_UNQUOTED/E_DUP
python $S/evidence.py --work $WORK              # 重新绑定
python $S/audit.py --work $WORK                 # 复核
```

剩余阻断项写在 `repair_brief.md`，每条含问题、修法、当前主张与引文。只改被点名的笔记。两轮后仍存在阻断项时：把无法修复的问题写入 `uncertainty`，`status` 置 `partial`，并在 `check.py` 中确认 `status_honesty` 通过。

## 5. 不应作为“修复”的做法

- 删除引文以消除 `E_NO_EVIDENCE`；
- 把所有 `state` 改成 `agent_inference` 以消除语气类告警；
- 改写引文使其与主张一致；
- 删除整个章节的笔记以消除 `E_COVERAGE`。
这些做法会让 `status` 与证据质量脱节，属于事实性错误而非修订。
