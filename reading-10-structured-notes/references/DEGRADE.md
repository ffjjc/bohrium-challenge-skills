# 降级与异常处理

原则：任何一步失败都要留下可复核的痕迹（`uncertainty`、`capabilities.json`、`outline.json` 的 `warnings`），不允许静默跳过、不允许用常识补全原文没有的内容。

## 1. 文本层问题

| 现象 | 判定信号 | 处理 |
|-|-|-|
| PDF 无文本层 | `extract.py` 输出 `page N: only x chars`；`pages.json` 该页 `lines` 为空 | 若有 `pdftoppm`+`tesseract`，脚本自动 OCR 并在 `warnings` 标注；否则按 `FALLBACK.md` 用渲染工具读页面图像 |
| 文本层乱码 | 出现 `Ð¡Ëµ` 之类或大量 `?` | 检查 PDF 字体编码；改用 `-raw` 模式的抽取结果；仍乱码则视为无文本层 |
| 抽取缺字 | 句子在 `,`/`-` 处断裂 | `extract.py` 已做断词合并；若仍有残留，引用时按原文保留，不改写 |
| 数学符号错位 | `√ values`、`dk` 与下标分离 | 只引用可读句子；公式本身不作为证据，引用其文字说明句 |

## 2. 版面问题

- 症状：句子左右交错、段落顺序错乱、标题与正文粘连。
- 判定：`outline.json` 的 `warnings` 含编号跳号；`blocks.json` 的 `two_column=true` 但块内出现两段无关内容。
- 处理顺序：① 检查 `gutter` 是否落在栏间空白（可在 `pages.json` 的 `lines` 中数位置）；② 用 `layout.py --max-block-chars 600` 重切；③ 仍失败时按单栏重跑（把 `blocks.json` 中该材料的 `two_column` 置 `false` 并重跑 `outline.py`），并在 `uncertainty` 声明“版面自动识别失败，段落边界为近似值”。

## 3. 缺页与页码偏移

- 章节编号跳号、页码中断超过 1 页 → 视为缺页，在 `uncertainty` 写明“第 N–M 页缺失，相关结论未核对”。
- 印刷页码与 PDF 序号存在固定偏移时，笔记统一用 `block` 的 PDF 页码，并在 `uncertainty` 注明偏移量。

## 4. 表格与图

- 表格单元格在 `pdftotext -layout` 下常以文本流出现（如 `Table 3: ... base 6 512 2048 8 64`）。本地规则无法可靠还原行列，因此：
  - 正文句子中的数值照常引用；
  - 仅出现在表格中的数值，可在 `card.results` 中给出，并标 `from_table: true` 与 `unverified_cells: true`；
  - 不得声称“表中第 3 行显示……”这类未核对的定位。
- 图注作为 `caption` 块引用，说明“图 N 报告……”，不把图内文字当正文结论。

## 5. 材料与契约缺失

| 情况 | 处理 |
|-|-|
| 无 `case.json` | `contract.py` 用默认结构，`contract_report.json` 记 `contract_source: none`；`case_id` 自拟并在 `uncertainty` 说明 |
| 契约字段名无法映射 | `contract_report.json` 的 `mapping` 记 `generated`，`check.py` 报 `required_present`；此时按字段类型给默认值（字符串→主结果摘要，数组→笔记数组，对象→卡片） |
| 严格 schema（`additionalProperties:false`） | 不新增键；把 `uncertainty` 内容并入契约允许的字段 |
| 多材料 | block 带 `m1:`/`m2:` 前缀；笔记 `source` 区分来源；跨论文比较必须在笔记中声明指标、数据集、划分是否可比 |

## 6. 预算与超时

- 材料包超过 45000 字符：`coverage.py --budget 30000`，优先保留摘要、结果、方法、结论，压缩引言与相关工作。
- 单次运行超时：各阶段可独立重跑且幂等（只覆盖本阶段产物），从中断的阶段继续执行即可。
- 模型请求接近上限：跳过语义审查第二遍，直接以机器检查结果交付，`status` 置 `partial` 并在 `uncertainty` 说明“未完成语义复核”。

## 7. 何时必须放弃自动流程

同时满足以下两条时，改用 `FALLBACK.md`：(1) `capabilities.json` 中 `has_pdftext=false` 且 `has_ocr=false`；(2) 材料为扫描 PDF。此时结构化笔记仍可产出，但每条锚点必须标 `text_source: ocr|vision`，`status` 最高为 `partial`。
