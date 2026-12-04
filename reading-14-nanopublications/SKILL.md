---
name: nanoevidence-pro
description: Turn a real scientific paper into atomic, condition-preserving scientific claims, bind each claim to a verbatim minimal-sufficient evidence span, verify semantic support, and export valid four-graph nanopublications (TriG + JSON). Use when a task asks for nanopublications, claim decomposition, evidence anchoring, knowledge units from papers, provenance export, or verification of proposed claims against supplied material.
---

# NanoEvidence-Pro · 原子断言与可核验来源

把一个真实案例（`case.json` + 论文材料）走完：解析 → 候选语句 → 原子断言 → 证据绑定 → 语义校验 → 四图纳米出版物 → 契约结果。本文件是流程；规则在 `docs/rules.md`，字段在 `docs/fields.md`，词表在 `docs/vocabulary.json`，形状（SHACL 子集）内嵌在 `scripts/nanoev/verify.py` 的 `SHAPES_TTL` 常量中，`--shapes PATH` 可指向外部 `.ttl` 覆盖。

## 何时用 / 何时不用

用：需要从论文中得到可核查的科学断言、需要每条断言定位到原文、需要 TriG/JSON 形式的知识单元、需要检查给定断言是否有原文支撑。

不用：只需摘要或翻译（用别的 Skill）；需要复现数值计算；需要跨论文事实核查（本 Skill 只判断断言是否忠于所给材料，不判断论文结论在现实中是否成立）。

## 四步执行

工作目录约定：脚本读 `/input/case.json`，中间件写 `/app/work`，最终产物写 `/app/output`。三个参数都可覆盖。

非 Linux 环境下这三个默认值是 POSIX 绝对路径，必须显式传参（如 `--case D:\work\case.json --work D:\work\w --out D:\work\o`），否则会被解析到当前盘符根目录。`prepare` 只写 `--work`，不写 `--out`。

```sh
SKILL=<本 Skill 根目录>
python3 $SKILL/scripts/run.py prepare --case /input/case.json --work /app/work
```

1. **prepare**：解析 PDF（`pdftotext -layout`）、切页/块、识别章节与图表、抽取元数据，生成 `index.json` 与 `candidates.md`（机械预筛后的候选句，带 `[p5-b3#s2]` 句柄）。终端会打印页数、块数、表格数、需要目视核对的页、缺失的元数据字段。
2. **写工作单**：读 `candidates.md`（不要要求读全文），按 `docs/rules.md` 抽 8–15 条断言，写成 `/app/work/ledger.json`。`quote` 从候选句复制即可，空白差异由脚本回填。
3. **compile**：机械检查原子性、绑定证据并收缩到最小充分跨度、计算支持向量、实体与词表规范化、去重、生成 `nanopubs.trig` / `claims.json` / `audit.json`。

```sh
python3 $SKILL/scripts/run.py compile --work /app/work --out /app/output
```

   终端会逐条打印 `needs_split` / `insufficient` / `unresolved` 及原因。只对**这些条目**做一次定向修订（拆分、补条件、换证据），最多两轮；不要重写已通过的条目。
4. **verify + result**：

```sh
python3 $SKILL/scripts/run.py verify --work /app/work --out /app/output
python3 $SKILL/scripts/run.py result --case /input/case.json --work /app/work --out /app/output
```

   `verify` 重读 TriG 与原文做九层校验（工作单一致、语法解析、命名图与九条良构、SHACL 子集、证据重定位、语义支持、JSON↔TriG 一致、页码/DOI/因果一致、内容标识重算），并重算每个内容标识；`result` 按 `case.json` 的 `output_contract` 装配 `result.json`。若无 `output_contract`，按 `docs/fields.md` §7 的内置结构输出并写 `contract_check.found = false`，这是受支持的状态，不是错误。任一步返回 2 表示"已产出但有待复核项"，不是失败。

## 工作单最小形态

```json
{
  "schema": "nanoev-ledger/1",
  "case_id": "case-01",
  "claims": [{
    "cid": "C01",
    "statement": "Regenerated LiFePO4 retains 83% of its initial capacity after 500 cycles at 1C.",
    "subject": {"label": "regenerated LiFePO4 cathode"},
    "predicate": "maintains",
    "object": {"label": "capacity retention", "value": 83, "unit": "%"},
    "qualifiers": {"cycles": "500 cycles", "current_rate": "1C"},
    "polarity": "positive",
    "modality": "asserted",
    "assessment": "direct",
    "claim_type": "experimental_result",
    "evidence": [{"source": "S1", "quote": "…retains 83% … after 500 cycles…", "locator": {"page": 6}, "role": "measurement"}]
  }]
}
```

字段与取值见 `docs/fields.md`；词表见 `docs/vocabulary.json`（未收录谓词会被降级为 `nev:associatedWith` 并告警）。

## 质量门（脚本自动判定，不可手填）

| 门 | 判据 | 未过时怎么办 |
|---|---|---|
| 原子性 | 六类违规全不触发 | 按打印的 `split_points` 拆分或补条件 |
| 证据充分 | 支持向量最小值 ≥ 0.8 | 扩大一句、补第二条证据，或扣留 |
| 证据可定位 | 引文能在原文按偏移重找 | 换引文；不要改偏移 |
| 良构 | 九条判据全过 | 修结构，不绕过 |
| 契约 | `result.json` 字段与类型符合 | 补 `null` + 原因，不编值 |

## 输出物

`nanopubs.trig`（每条断言四图）、`claims.json`（与 TriG 同构的 JSON）、`audit.json`（判定链与扣留原因）、`verification.json`、`REPORT.md`（人读：断言—证据表、支持向量、证据原文）、`result.json`（契约结果）。

## 边界与失败处理

- **只判断忠实性**：断言是否忠于所给材料、证据是否支持它；不判断科学结论是否为真。
- **不虚构**：缺 DOI/作者/年份就写 `null` 并进 `uncertainty`；不补外部知识。
- **扫描件**：页字符数过低会在 `index.json` 的 `needs_vision` 中列出；可用 `pdftoppm` 渲染该页核对，无法核对就不抽该页的断言。
- **找不到支撑**：扣留并在 `audit.json` 写明缺什么；不删掉整篇的断言来"提高准确率"。
- **材料不可读**：`prepare` 返回 1 并打印原因；此时输出 `status: indeterminate` 的结果，说明缺什么。
- **标识**：纳米出版物 IRI 使用 RA 式内容标识（`RA` + 43 字符），第三方可用 `verify.py` 重算；**不是**官方 trustyuri 测试套件认证的标识，文档中不得声称兼容。
- **不发布**：产物标记为 `npx:DraftNanopub`，不向公共网络发布。

## 最小调用示例（示例数据，不是正式结果）

```sh
cd $SKILL/examples
python3 ../scripts/run.py all --case case.json --work work --out out --ledger ledger.json
```

示例材料是一段自造的两句式短文（`examples/passage.txt`），用于确认接口与退出码，不代表任何真实论文。`work/` 与 `out/` 由该命令现场生成，Skill 包内不预置任何示例输出文件。

上条命令在本机实测的输出（示例，非正式案例）：

```
atomicity: 4/4 atomic (1.00)
binding: 4/4 bound; support pass 1.00
linking: 4 claims, 7 terms, 0 duplicate(s), 0 variant(s)
published 4 nanopublications (201 quads); withheld 0
verification: 39/39 checks passed (np=4, quads=201)
result.json: status=success, claims=4, uncertainty=4, contract=output_contract, issues=0
```

`out/result.json` 的头部形态（同一次示例运行，字段已按实际输出摘录）：

```json
{"case_id": "example-01", "status": "success",
 "sources": [{"id": "S1", "doi": null, "year": null, "pages": 1,
              "not_reported": ["authors", "year", "doi", "license"]}],
 "claims": [{"id": "C01", "claim_type": "experimental_result", "statement": "..."}],
 "uncertainty": ["..."], "contract": "output_contract"}
```

`examples/sample-20.json` 另给 10 段自造句、20 条断言的完整样例（含现象标签、条件、极性与模态），可用于核对字段填法与拆句粒度；注明为示例，不得作为任何评测答案。

## 维护

- 词表改动：编辑 `docs/vocabulary.json`，同时更新 `docs/fields.md` 的谓词列表。
- 形状改动：编辑 `scripts/nanoev/verify.py` 里的 `SHAPES_TTL` 常量（Turtle 文本），或用 `--shapes PATH` 传入外部 `.ttl`；`verify.py` 只执行 `sh:targetClass`、`sh:path`、`sh:minCount`、`sh:maxCount`、`sh:nodeKind`、`sh:datatype` 六类构造，其余构造不会被静默当作通过。
- 规则改动：`docs/rules.md` 与 `scripts/nanoev/atomize.py` 的判据必须同步，否则报告中的原子性数字会与文档不一致。
