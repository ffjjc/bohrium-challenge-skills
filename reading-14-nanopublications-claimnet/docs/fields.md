# 工作单字段字典（ledger.json）

工作单是模型与脚本之间唯一的交换格式。字段名固定，不认识的字段会被忽略但写入 `audit.json` 的 `warnings`。

## 1. 顶层

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `schema` | string | 否 | 固定写 `nanoev-ledger/1` |
| `case_id` | string/int | 是 | 原样抄 `case.json` 的 `case_id`；不得改类型 |
| `sources` | array | 否 | 仅当需要覆盖自动识别到的元数据时填写；`id` 必须与索引中的 `sid` 一致 |
| `claims` | array | 是 | 断言数组，见下 |

## 2. claims[]

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `cid` | string | 是 | 本案例内唯一，建议 `C01`、`C02` |
| `statement` | string | 是 | 一条可用于人工复核的完整陈述句；不得含两个可独立判断真假的命题 |
| `subject.label` | string | 是 | 主语原文写法（可含缩写） |
| `subject.external` | array | 否 | `[{"scheme":"chebi","id":"12345"}]`；只在原文明确给出标识时填写 |
| `predicate` | string | 是 | 受控词之一：`increases` `decreases` `associated_with` `causes` `enables` `maintains` `has_value` `measures` `compares_with` `reports` |
| `object.label` | string | 是 | 宾语原文写法；条件不得写在宾语里 |
| `object.value` | number | 否 | 断言自带的量值；与 `object.unit` 成对出现 |
| `object.unit` | string | 否 | 单位原文写法（`%`、`mAh g-1`、`°C` …） |
| `qualifiers` | object | 否 | 键值对，值必须是原文可查的字符串，见第 3 节 |
| `polarity` | string | 是 | `positive` / `negative` / `uncertain` |
| `modality` | string | 是 | `asserted` / `hypothesis` / `prediction` / `possibility` |
| `assessment` | string | 是 | `direct`（原文直接报告）/ `inferred`（由多条证据推出）/ `conflict`（同条件下原文矛盾）/ `unsupported`（找不到支撑） |
| `claim_type` | string | 否 | `experimental_result` / `quantitative_comparison` / `mechanism` / `method_performance` / `material_property` / `observation` / `theoretical_conclusion` / `negative_result` / `limitation` |
| `evidence` | array | 是 | 见第 4 节 |

## 3. qualifiers 的键

固定键优先，其他键允许但需在 `audit.json` 中保留原文写法。

`temperature`、`time`、`cycles`、`voltage`、`current_rate`、`pressure`、`atmosphere`、`electrolyte`、`solvent`、`ph`、`concentration`、`dose`、`sample`、`population`、`species`、`comparator`、`method`、`instrument`、`site`、`statistics`、`sample_size`。

规则：

- 值必须能在原文中找到（绑定器会检查），不得把推断写成条件。
- `comparator` 只在存在明确对照时填写；没有对照的比较句必须改写。
- `statistics` 记录检验类型、统计量与 p 值，例如 `"two-sided t-test, p = 0.03"`；原文只给 `p < 0.05` 就照录，不得补自由度。
- 原文未报告的条件留空，并在 `verification` 的 `uncertainty` 中登记，不写 `"not specified"` 之类占位文本作为条件值。

## 4. evidence[]

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `source` | string | 是 | 索引中的 `sid`（`S1`、`S2`） |
| `quote` | string | 是 | 从 `candidates.md` 或原文复制的片段；允许空白折叠，脚本会回填为逐字原文 |
| `locator.page` | int | 建议 | 物理页号；用于多处匹配时消歧 |
| `locator.section` | string | 否 | `abstract` / `results` / `methods` … |
| `locator.block` | string | 否 | `p5-b3` 形式的块编号 |
| `role` | string | 否 | `measurement` / `condition` / `definition` / `contrast` / `statistic` / `caption` |

### 偏移语义

- 绑定器输出的 `start`/`end` 是 **UTF-8 解码（去 BOM）后全文的 Unicode 码点下标**，区间为 `[start, end)`，含原文换行，不折叠空白。
- 若模型给的 `quote` 与原文只有空白差异，脚本会用归一化匹配定位，然后把 `quote` **替换为原文的逐字片段**；导出物中永远不出现归一化后的引文。
- 页码是 `pdftotext` 的分页序号（第 1 页 = 1），与 PDF 物理页一致；印刷页码可能不同，导出物只记录物理页。

## 5. 输出物

| 文件 | 内容 |
|---|---|
| `claims.json` | 与 TriG 同构的 JSON 视图，供契约映射与人工核对 |
| `nanopubs.trig` | 每条断言一个四图纳米出版物 |
| `audit.json` | 原子性判定、绑定结果、去重组、扣留原因、`rdf_sha256` |
| `verification.json` | 六层校验的逐项结果 |
| `REPORT.md` | 人读报告：断言—证据表、支持向量、证据原文 |
| `result.json` | 按 `case.json` 的 `output_contract` 装配的正式结果 |

## 6. 状态取值

`success`：全部断言绑定成功且六层校验通过；`partial`：有扣留项、未决项或校验失败；`indeterminate`：没有任何断言可以绑定；`refused`：材料不可读，无法开始。

## 7. 何时不要新增字段

契约声明了字段清单时，`result.json` 只输出清单内字段；其余信息留在 `claims.json` 与 `REPORT.md`。契约未声明时使用内置默认结构，并把 `contract_check.found = false` 写进结果，说明这是默认结构而非官方结构。

## 8. 工作单可由脚本生成

`run.py auto` 会用 `scripts/nanoev/claimgen.py` 生成首版 `work/ledger.json`（字段完全遵守本文件），再走 compile/verify/result。
生成器只在原句中取值：`statement` 就是原句（仅修复换行连字符与空白），`object.value` 只在原句出现该量且单位属物理量时填写，`qualifiers` 只复制原句条件。
需要更高精度时读 `work/candidates.md` 手工改这份 ledger，再单独跑 `compile`；两种来源的字段校验与质量门完全相同。
