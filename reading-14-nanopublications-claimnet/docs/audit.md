# 断言网络审计：判据与输出

`run.py audit` 在正常抽取链路之后，把断言组装成网络，再从网络产生可执行的发现。判据都在 `scripts/nanoev/graph.py` 与 `scripts/nanoev/audit.py`，本文件说明"什么算一个发现"以及"发现如何被复核"。

## 1. 网络

| 节点 | 来源 | 说明 |
|---|---|---|
| `claim` | 每条断言 | 带 statement、claim_type、section、value、unit、主体/客体键 |
| `entity` | 主体与客体的头部名词短语 | `entity_key` 取过滤后的最后两个实词（`the regenerated LiFePO4 cathode` → `lifepo4 cathode`），用于连通 |

| 边 | 判据 |
|---|---|
| `subject` / `object` | 断言指向其实体节点 |
| `shares_entity` | 两条断言共用实体，但对象与数值无可比性 |
| `same_quantity` | 主体全键、客体全键相同（`full_key`，去掉 the/same/its 等），数值不可比 |
| `same_value` / `near_value` / `value_conflict` | 主体与客体全键相同、单位相同：数值相等 / 相差 ≤10% / 相差 >10% |

冲突判定同时要求**主体全键**相同，因此"再生阴极"和"原始阴极"不会被误判为矛盾。

## 2. 发现（findings）

| kind | 级别 | 判据 | 复核方式 |
|---|---|---|---|
| `value_conflict` | high | 同主体、同客体、同单位，两个数值相差 >10% | 两条断言的证据都在 `evidence[]` 中，含页码 |
| `overbroad` | high | 断言含 all/always/never/only/must 等，证据原句没有 | 对照 `quote` 即可判断 |
| `causal_overreach` | high | 断言含 causes/leads to/because/proves，证据既无因果词也无机制词 | 改 `associated_with` 或换证据 |
| `missing_condition` | medium | 有数值但 `qualifiers` 为空 | 从原句复制温度/倍率/循环数 |
| `cross_section_duplicate` | low | 两个不同章节的断言完全同值 | 合并为一条双证据断言 |
| `citation_dependency` | low | 证据原句带 `[12]` 类引用，数值是转引 | 换成本文报告该数值的句子 |
| `entity_concentration` | info | 复用最多的实体及其断言数 | 作为"这篇论文测了什么"的入口 |

每条发现都带 `claims`（涉及的断言 id）、`detail`（人读说明）、`action`（处理建议）与 `evidence`（逐条引文 + 页码），因此可以逐条复核，不需要回头通读全文。

## 3. 输出

| 文件 | 内容 |
|---|---|
| `graph.json` | `nodes`、`entities`、`edges`、`stats` |
| `findings.json` | `findings[]` 与 `counts`、`summary`（按级别计数） |
| `queries.json` | 由断言模板生成的 8–10 个可回答问题，每题带 `claims` 与页码 |
| `AUDIT.md` | 人读表：网络规模与发现清单 |
| `result.json` | 追加 `claim_graph`（统计）、`audit`（级别计数）、`findings`、`queries` 四个键 |

## 4. 边界

- 只审计**同一篇材料内部**的一致性；跨论文比对不在本 Skill 范围。
- `value_conflict` 只对同主体同客体成立；不同样品之间的差异属于实验设计，不是矛盾。
- 发现不是结论：`high` 表示"读者必须看到这一条"，最终取舍仍由作者在 `result.json` 的 `uncertainty` 里说明。
- 只有通过原子性与支持门的断言才进入网络；被扣留的断言在 `audit.json` 中单独记录。
