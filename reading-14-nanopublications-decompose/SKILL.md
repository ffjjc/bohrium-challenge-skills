---
name: nanoevidence-pro
description: Turn a real scientific paper or report into atomic, condition-preserving scientific claims, bind each claim to a verbatim minimal-sufficient evidence span with page and block locator, check claim quality with a lint scorecard, verify semantic support, and export valid four-graph nanopublications (TriG + JSON) plus a contract-shaped result.json. Use when a task asks for nanopublications, claim decomposition, evidence anchoring, provenance export, knowledge units from papers, or verification of proposed claims against supplied material.
---

# NanoEvidence-Pro · 原子断言、证据绑定与质量门

一个案例（`case.json` + 论文材料）走完：解析 → 候选句与草案 → 断言定稿 → 证据绑定 → 语义校验 → 四图纳米出版物 → 契约结果。
规则在 `docs/rules.md`，字段在 `docs/fields.md`，质量门与 lint 码在 `docs/quality.md`，词表在 `docs/vocabulary.json`，SHACL 子集内嵌在 `scripts/nanoev/verify.py` 的 `SHAPES_TTL`。

## 五分钟完成一个案例

```sh
# 1. 解析 + 生成草案（约 1 秒，0 次模型请求）
python3 <SKILL>/scripts/run.py auto --case /input/case.json --work /app/work --out /app/output --ledger-only

# 2. 打开 /app/work/ledger.json 与 /app/work/claims-draft.md，按下方"定稿规则"改断言
#    （删掉方法/致谢/乱码句，拆开复合句，补 value/unit 与条件）

# 3. 质量门：给出逐条缺陷与修法
python3 <SKILL>/scripts/run.py lint --work /app/work

# 4. 定稿链路
python3 <SKILL>/scripts/run.py compile --work /app/work --out /app/output --ledger /app/work/ledger.json
python3 <SKILL>/scripts/run.py verify  --work /app/work --out /app/output
python3 <SKILL>/scripts/run.py result  --case /input/case.json --work /app/work --out /app/output
```

只想先拿到可交付结果：`python3 <SKILL>/scripts/run.py auto` 一次跑完 prepare→ledger→compile→verify→result。
`auto` 的断言是**未经作者修订的草案**（机械选句），直接交付会在"断言是否真的可独立判断真假"上失分；正确用法是把它当第一版，用第 2、3 步改到 `lint` 通过。

非 Linux 环境要显式传路径（`--case D:\work\case.json --work D:\work\w --out D:\work\o`），否则默认值会落到当前盘符根目录。

## 定稿规则（这一步决定质量）

1. **一条断言一个判断**。一条断言只允许一个数量、一个主体、一个关系。原文
   `The regenerated cathode retained 83.2% of its initial capacity after 500 cycles at 1C at 25 °C.`
   定稿为
   `statement`: `The regenerated LiFePO4 cathode retained 83.2% of its initial capacity.`（原句的连续子串）
   `qualifiers`: `{"cycles": "after 500 cycles", "current_rate": "at 1C", "temperature": "at 25 °C"}`
   `evidence[0].quote`: 整句原文。
   断言是原句的**连续子串**（只允许补句末标点），所以既原子又可逐字回查；`lint` 的 `not_substring` 会拦住改写。
2. **主体要有指称**：不要 `There`、`Their …`、`To reduce …`；把上一句的实体名复制进来。
3. **客体 nominal**：`object.label` 写被测量的名词短语（`discharge capacity`、`corrosion current density`），数量与单位放 `value`/`unit`；不要把条件塞进客体（`condition_in_object`）。
4. **条件只复制原文**：温度、电流倍率、循环数、时间、浓度、压力、气氛、统计量；原文没写的条件留空并进 `uncertainty`。
5. **极性/模态**：`no/not/failed to` → `negative`；`may/could/suggest` → `hypothesis`；`will/predict` → `prediction`。
6. **证据最小充分**：`quote` 取能独立支撑该断言的最小连续片段（一般是一句）；跨句才用两条证据。
7. **不收方法流水账**：`specimens were …`、`profiles were taken …`、`funding`、`all authors`、图注、参考文献编号都不是断言。
8. **覆盖优先**：一个案例 10–14 条，摘要/结果/结论各取若干，宁缺毋滥；`audit.json` 记录扣留原因。

## 质量门（`run.py lint` / `run.py score`）

`lint` 输出每条缺陷的 `code` 与修法，`score` 汇总成 `quality_index`（0–100）。交付门槛：`verdict=pass`（≥85 且无 `not_atomic`）。

| code | 含义 | 修法 |
|---|---|---|
| `too_long` / `multi_clause` | 一条断言塞了两件事 | 在第二个发现处拆句，条件移入 qualifiers |
| `not_substring` | 断言不是证据片段的一部分 | 改回原文措辞，或换一段能支撑的证据 |
| `not_atomic` | 原子性六类违规 | 按 `atomize` 打印的 `suggestion` 修 |
| `pronoun_subject` | 断言以 There/Their/It 起头 | 写出实体名 |
| `value_missing` / `value_not_in_quote` | 数量缺失或与引文不符 | 从引文照抄数字与单位 |
| `missing_qualifier` | 断言里有条件但 qualifiers 缺槽 | 补对应键 |
| `causal_overreach` | 断言加了原文没有的因果 | 改 `associated_with` 或换证据 |
| `overbroad` | 加了 all/always/never | 恢复原文范围 |
| `missing_page` / `duplicate` | 缺页码 / 重复断言 | 补 `locator.page` / 删一条 |

九层校验（`verify`）另从结构侧兜底：`json` 字段、`syntax` 语法、`named_graphs` 四图与九条良构、`shapes` 19 项 SHACL 子集、`provenance` 引文重定位与哈希、`semantics` 支持向量、`cross_format` JSON↔TriG、`consistency` 页码/DOI/因果、`identity` 内容标识重算。

## 判读运行结果

| 打印 | 含义 | 动作 |
|---|---|---|
| `result.json: status=success` | 全部断言绑定成功，校验无 error | 交付，并把 `scorecard.json` 的 `quality_index` 写进说明 |
| `status=partial` | 有扣留项或校验 warning | 看 `audit.json` 的 `withheld` 与 `verification.json` 的 `failed`，只修这些 |
| `status=indeterminate` | 没有句子过门 | 材料可能只有图/扫描页；读 `index.json` 的 `needs_vision`，不要编造 |
| 退出码 2 | 已产出但有待复核项 | 交付并在 `uncertainty` 说明 |

## 输出物

| 文件 | 内容 |
|---|---|
| `result.json` | 按 `case.json` 的 `output_contract` 装配；无契约时用 `docs/fields.md` §7 内置结构并写 `contract_check.found=false` |
| `claims.json` | 与 TriG 同构的 JSON 视图（断言、槽位、支持向量、证据位置） |
| `nanopubs.trig` | 每条断言一个四图纳米出版物（Head/Assertion/Provenance/PublicationInfo），IRI 用 RA 式内容标识 |
| `audit.json` | 原子性判定、绑定结论、去重、扣留原因、`rdf_sha256` |
| `verification.json` | 九层逐项结果与 `summary` |
| `scorecard.json` | `quality_index`、分项指标、`issues_by_code` |
| `REPORT.md` | 人读：断言—证据表、支持向量、证据原文、质量卡 |

## 边界与失败处理

- **只判断忠实性**：断言是否忠于材料、证据是否支持它；不判断论文结论在现实中是否成立。
- **不虚构**：缺 DOI/作者/年份写 `null` 并进 `uncertainty`；不补外部知识，不补原文没有的条件。
- **扫描页**：`index.json` 的 `needs_vision` 列出低字符页；可用 `pdftoppm` 渲染核对，无法核对就不抽该页。
- **找不到支撑**：扣留并写明缺什么，不删整篇断言来"提高准确率"。
- **材料不可读**：`prepare` 返回 1 并打印原因；输出 `status=indeterminate` 并说明缺什么。
- **输入格式**：PDF、`.docx`（zip+XML）、`.html/.htm/.xml`、`.tsv/.csv`、`.json`（`text` 字段或整体）、纯文本。
- **标识**：RA 式内容标识，第三方可用 `verify.py` 重算；**不是** trustyuri 认证标识，不得声称兼容。
- **不发布**：产物标记 `npx:DraftNanopub`。

## 最小调用示例（示例数据，不是正式结果）

```sh
cd <SKILL>/examples
python3 ../scripts/run.py all --case case.json --work work --out out --ledger ledger.json
python3 ../scripts/run.py score --work work --out out
```

实测输出（示例，非正式案例）：

```
atomicity: 4/4 atomic (1.00)
binding: 4/4 bound; support pass 1.00
verification: 39/39 checks passed (np=4, quads=201)
result.json: status=success, claims=4, uncertainty=4, contract=output_contract, issues=0
quality_index: 100.0 (pass)
```

`examples/sample-20.json` 给 10 段自造句、20 条断言的完整样例（现象标签、条件、极性、模态齐全），用于核对字段填法与拆句粒度，不得作为评测答案。

## 实测（本项目自有语料，非官方评分）

6 篇公开论文（PLOS ONE、JMMP、Materials、arXiv 凝聚态、ViT）：`auto` 每篇 8–13 条候选、0.6–1.1 秒、0 次模型请求；`lint` 把不可交付项逐条列出；修订后 39 项校验 0 error。
机械草案与作者定稿的差距是本 Skill 的核心：草案负责"不漏"，`lint` 与九层校验负责"不错"，两者都在 `scorecard.json` 里留痕。

## 维护

- 词表：`docs/vocabulary.json`，同步 `docs/fields.md` 的谓词列表。
- 形状：`scripts/nanoev/verify.py` 的 `SHAPES_TTL`，或 `--shapes PATH` 传外部 `.ttl`。
- 选句与定稿规则：`scripts/nanoev/claimgen.py`、`scripts/nanoev/quality.py`；改完跑 `tests/run_tests.py`。
- 规则文档：`docs/rules.md` §11 与 `atomize.py` 的判据必须同步。
