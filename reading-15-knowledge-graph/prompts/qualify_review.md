# 条件与限定槽补齐指令（模块6/创新B）

对 `/app/work/relations.json` 中 quantifiers 不完整的关系，回读原文补齐；**原文未报告就留空**，不推断、不跨篇搬运。

## 补齐对象（优先序）

1. 定量关系（outperforms/reduces/affects/compares/reports）缺 `metric/value/unit` 或 `condition` 者。
2. `modality` 未知者：按原文语气标 reported/hedged/hypothesized/inferred/transferred。
3. `negation` 未标者：原文含 "not/no/without/failed to/lack" 等否定则标 true。
4. `comparison_target` 缺失的 outperforms/compares：从原文找比较基准。

## 操作

- 回读 `evidence[].paragraph_id` 对应段落原文；必要时读相邻段落（正文与图表联合证据时在 quote 中注明图表编号）。
- 修改 `/app/work/relations.json` 对应 `qualifiers` 字段。
- 原文未报告的量，保持 `null`/空串，并把这些项追加到 `/app/work/uncertainty_items.json`（`{"kind":"qualifier_unreported","relation_id":"...","field":"condition"}`）。

## 纪律

- 数值/单位/条件必须原文有据；缺失即显式缺失。
- 不同实验条件下的结果保留独立上下文，不合并。
