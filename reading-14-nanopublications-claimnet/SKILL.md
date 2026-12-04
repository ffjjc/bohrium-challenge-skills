---
name: nanoclaimnet
description: Build a verifiable claim network from a scientific paper - atomic claims with verbatim evidence, entity graph, cross-section numeric-conflict and overreach audit, and an answerable question index - then export four-graph nanopublications (TriG + JSON) and a contract-shaped result.json. Use when a task asks for nanopublications, claim networks, knowledge units from papers, consistency audit of reported values, provenance export, or verification of proposed claims against supplied material.
---

# NanoClaimNet · 断言网络与一致性审计

从一篇论文得到**可复核的断言网络**：断言（原子、带条件）→ 证据（逐字、可回原文）→ 实体与断言的图 → 发现（跨节数值冲突、越界因果、缺条件、转引依赖）→ 可回答问题索引 → 四图纳米出版物。

规则在 `docs/rules.md`，字段在 `docs/fields.md`，质量门在 `docs/quality.md`，网络与发现判据在 `docs/audit.md`，词表在 `docs/vocabulary.json`，SHACL 子集内嵌在 `scripts/nanoev/verify.py` 的 `SHAPES_TTL`。

## 五分钟完成一个案例

```sh
# 1. 解析 + 草案 + 定稿链路 + 网络审计（约 1 秒，0 次模型请求）
python3 <SKILL>/scripts/run.py audit --case /input/case.json --work /app/work --out /app/output

# 2. 读 /app/output/AUDIT.md 与 findings.json，按"定稿规则"改 /app/work/ledger.json
#    （删方法流水账、拆复合句、补 value/unit 与条件）

# 3. 质量门与网络重算
python3 <SKILL>/scripts/run.py lint  --work /app/work
python3 <SKILL>/scripts/run.py audit --case /input/case.json --work /app/work --out /app/output
```

`audit` 是 `auto` 的超集：它在抽取之后追加 `graph.json`、`findings.json`、`queries.json`、`AUDIT.md`，并把 `claim_graph`、`audit`、`findings`、`queries` 写进 `result.json`。
机械产物是**草案**：`lint` 若报 `verdict=revise`（`quality_index<85` 或存在 `not_atomic`），必须修完再交付。

非 Linux 环境显式传路径（`--case D:\work\case.json --work D:\work\w --out D:\work\o`）。

## 定稿规则（决定断言质量）

1. 一条断言一个判断：一个主体、一个关系、一个数量。
   原文 `The regenerated cathode retained 83.2% of its initial capacity after 500 cycles at 1C at 25 °C.`
   → `statement` 取原句连续子串 `The regenerated LiFePO4 cathode retained 83.2% of its initial capacity.`
   → `qualifiers` 收 `after 500 cycles` / `at 1C` / `at 25 °C`
   → `evidence[0].quote` 用整句。
2. 主体要有指称，不用 There/Their/To；客体写名词短语，条件进 qualifiers。
3. 条件只复制原文，原文没写就留空并进 `uncertainty`。
4. 极性（no/not/failed to → negative）与模态（may/suggest → hypothesis；will/predict → prediction）按原文措辞。
5. 不收方法流水账、致谢、基金、图注、参考文献编号。
6. 一个案例 8–14 条；覆盖摘要/结果/结论；扣留项写进 `audit.json` 的 `withheld`。

## 网络与发现

| 发现 | 级别 | 判据 |
|---|---|---|
| `value_conflict` | high | 同主体、同客体、同单位，两个数值相差 >10% |
| `overbroad` | high | 断言含 all/always/never，证据原句没有 |
| `causal_overreach` | high | 断言含 causes/leads to/because，证据无因果或机制措辞 |
| `missing_condition` | medium | 有数值但 qualifiers 为空 |
| `cross_section_duplicate` | low | 两章节出现完全相同的值 |
| `citation_dependency` | low | 证据原句带 `[12]` 类引用，数值属转引 |
| `entity_concentration` | info | 复用最多的实体，作为"这篇论文测了什么"的入口 |

每条发现带涉及断言的 id、说明、处理建议与逐条引文页码，可直接复核。判据与边界见 `docs/audit.md`。

## 判读运行结果

| 打印 | 含义 | 动作 |
|---|---|---|
| `status=success` + `lint` 通过 | 断言全部绑定、校验无 error、质量门通过 | 交付，附 `scorecard.json` 与 `AUDIT.md` |
| `status=partial` | 有扣留项或校验 warning | 看 `audit.json` 的 `withheld` 与 `verification.json` 的 `failed` |
| `status=indeterminate` | 没有句子过门 | 读 `index.json` 的 `needs_vision`，不要编造 |
| `audit` 报 high 发现 | 有矛盾或越界表述 | 按 `action` 修工作单，重跑 `audit` |

## 输出物

| 文件 | 内容 |
|---|---|
| `result.json` | 契约字段 + `claim_graph` + `audit` + `findings` + `queries` |
| `claims.json` | 与 TriG 同构的断言视图（槽位、支持向量、证据位置） |
| `graph.json` | 断言/实体节点与类型化边 |
| `findings.json` | 审计发现与级别计数 |
| `queries.json` | 可回答问题索引（问题、答案、断言 id、页码） |
| `nanopubs.trig` | 每条断言一个四图纳米出版物，RA 式内容标识 |
| `verification.json` | 九层校验逐项结果 |
| `scorecard.json` | `quality_index` 与分项指标 |
| `AUDIT.md` / `REPORT.md` | 人读：网络规模、发现清单、断言—证据表 |

## 边界与失败处理

- **只判断忠实性**：断言是否忠于材料、证据是否支持它；不判断论文结论在现实中是否成立。
- **不虚构**：缺 DOI/作者/年份写 `null` 并进 `uncertainty`。
- **扫描页**：`index.json` 的 `needs_vision` 列出低字符页；无法核对就不抽该页。
- **材料不可读**：`prepare` 返回 1 并说明；输出 `status=indeterminate`。
- **输入格式**：PDF、`.docx`、`.html/.htm/.xml`、`.tsv/.csv`、`.json`、纯文本。
- **标识**：RA 式内容标识，可由 `verify.py` 重算；不是 trustyuri 认证标识。
- **不发布**：产物标记 `npx:DraftNanopub`。

## 最小调用示例（示例数据，不是正式结果）

```sh
cd <SKILL>/examples
python3 ../scripts/run.py audit --case audit-case.json --work audit-work --out audit-out --ledger audit-ledger.json
python3 ../scripts/run.py score  --work audit-work --out audit-out
```

`audit-passage.txt` 与 `audit-ledger.json` 是**自造材料**（文件首行已注明），只用于演示网络、发现与问题索引的接口，不代表任何真实论文结果，也不得作为评测答案。

实测输出（同一示例）：

```
verification: 39/39 checks passed (np=5, quads=244)
claim graph: 5 claims, 6 entities, 5 claim-claim edges
audit: 2 findings (high 0 / medium 1 / low 0 / info 1)
queries: 5 answerable questions
quality_index: 86.2 (pass)
```

## 与同类作品的区别

- 断言层与证据层沿用本项目 v3 的判据（子串断言、条件槽、九层校验），保证可复核；
- 新增的是**网络层**：把断言之间的实体与数值关系显式化，把"这篇论文自相矛盾/说得过头/缺条件"变成可计算的发现，而不是留给读者记忆；
- 因此交付物不止"一份抽取结果"，还有"一份可直接执行的审计意见"与"一份可回答问题索引"。

## 维护

- 网络与发现判据：`scripts/nanoev/graph.py`、`scripts/nanoev/audit.py`，与 `docs/audit.md` 同步。
- 选句与定稿：`scripts/nanoev/claimgen.py`、`scripts/nanoev/quality.py`。
- 形状：`scripts/nanoev/verify.py` 的 `SHAPES_TTL` 或 `--shapes PATH`。
- 改完跑 `tests/run_tests.py`（13 项）。
