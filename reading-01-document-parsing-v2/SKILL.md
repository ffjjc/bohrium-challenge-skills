---
name: sciparse-pro
description: 把科研 PDF 解析成可复核的结构化结果（正文、章节层级、表格、公式、图表题注、参考文献），每个块都带页码与 bbox 证据，并在结束时用渲染页做像素级遗漏审计、给出质量门与待复核队列。当任务要求「提取这篇 PDF 的正文/表格/公式」「按原版面顺序输出」「给出可回溯到原文的解析结果」或「确认有没有漏页漏段」时使用。覆盖单栏、双栏、三栏、跨栏图表、跨页表格、编号公式、页眉页脚与脚注，以及无文字层/乱码字体的异常页面。不适用于手写识别、整页图像理解、PDF 生成或编辑、以及需要理解图表科学含义的问答。
version: 2.0.0
license: MIT
---

# SciParse-Pro

一条命令把 PDF 变成 `result.json` + 证据 + 人读版 Markdown：**零模型请求、零联网**。
每个输出块都带 `page`、`bbox`（PDF 点，左上原点）、`quote` 与 `method`，任何结论都能回到原文位置。

## 1. 什么时候用

**适用**：需要「提得全、排得对、拆得清、核得回」的文档解析任务——多栏论文的阅读顺序、章节层级、
表格行列与单元格归属、公式上下标与希腊字母、图表题注、参考文献、页眉页脚剔除，以及把结果交给下游
（翻译、问答、知识抽取）前需要结构化与证据的场景。

**不适用**：手写体识别、需要理解图表/公式科学含义的推理、PDF 生成与编辑、纯图片页面（本 Skill 只做
版面与文字，不做图像内容理解）、加密且无口令的 PDF。

## 2. 调用

```bash
SKILL_DIR=$(cd "$(dirname SKILL.md)" && pwd)
python3 "$SKILL_DIR/sci_parse.py" /input/INPUT.pdf --out /app/output --case /input/case.json
```

`--case` 指向平台提供的 `case.json`：脚本会读取其中的 `output_contract`，把契约要求的字段
**逐个绑定**并写出；未绑定字段输出 `{"status": "not_available", "reason": ...}`，不编造内容。

退出码：`0` = `complete` 或 `partial`（可用，但需读 `issues[]`）；`1` = `failed`；`2` = 用法错误。

常用开关：`--dpi 200`（小字更稳，慢约 1 倍）、`--no-render`（不栅格化，表格仅靠文字间隙，快但精度降）、
`--max-pages N`（先探前 N 页）、`--json`（结果打到 stdout）、`--quiet`。

## 3. 输入与输出

输入：一个 PDF（`/input/case.json` 与 `task.md` 提供任务与契约），无需联网、无需预置 OCR 服务。

输出（写到 `--out` 目录）：

| 文件 | 内容 |
|-|-|
| `result.json` | 契约绑定结果：`case_id`、`output_contract` 字段在前，随后是完整模型 |
| `document.md` / `document.html` | 人读版：标题层级、题注、公式行、Markdown 表格 |
| `evidence.jsonl` | 每块一条：`page`、`bbox`、`px_bbox`、`quote`、`method`、`char_offset`、`word_range` |
| `tables.json` | 表格逻辑结构：单元格、跨行跨列、识别方法与置信度 |
| `coverage.json` | 每页路由（text / ocr / failed）及原因 |
| `gate.json` | 质量门：逐条硬/软检查的实测值、阈值与结论 |
| `review_queue.json` | 待复核项：未覆盖的墨水区域、未识别标题、未绑定的契约字段，附最小上下文 |
| `self_check.json` | 质量分量、`issues[]`、各阶段耗时、已应用的修复 |
| `run_manifest.json` | 墙钟时间、计数、`model_requests`（恒为 0） |

`result.json` 主要字段：`status`、`pages`、`language`、`title`、`authors`、`abstract`、`sections`、
`blocks[]`、`tables[]`、`equations[]`、`symbols[]`、`references[]`、`figures[]`、
`structure_inventory`、`coverage`、`quality`、`issues`。

**读完再报告**：先看 `status`，再看 `issues[].code`（非空即有降级，必须说明），最后看 `quality.score`
（启发式，非概率；见 `docs/LIMITS.md`）。`partial` 时必须报出缺哪些页/哪些结构。

## 4. 证据闭合：用渲染页给解析结果做一次独立审计

解析靠文字层推断，推断错的时候文字层本身看不出来：整行没抽到、单元格是矢量轮廓、页面只抽到一半。
因此每次运行结束前，用**同一张渲染页**（表格检测已渲染，不额外开销）做三件事：

1. **像素级遗漏审计**（`ink_audit`）：把已解析块的 bbox 投影到页面栅格上，统计被覆盖的墨水比例，
   并把成片未覆盖区域输出为 `uncovered_regions[]`（页码 + bbox，单位 pt）。表格的框线按表格区域
   一并视为已覆盖。这一步曾在一篇 12 页期刊上发现：第 2 页只输出 449 字符，而文字层有 6231 字符——
   整页 93% 的内容在版面重组时被丢掉，原因是 `_recombine_shattered` 只保留了每个分片的**第一行**。
   该缺陷已修复，同页恢复后全篇块数由 191 升到 253。
2. **质量门**（`gate.json`）：逐条检查，`hard` 失败（词不可溯源、相对独立路径内容丢失、契约字段绑不上）
   会把 `status` 降为 `partial`；`soft` 失败（无标题、表格空单元格）只记 `degraded` 并进入复核队列。
   墨水覆盖率**不参与判定**，只作观测：照片、图表、色块本来就覆盖没有文字块认领的墨水，无 OCR 时无法区分。
3. **复核队列**（`review_queue.json`）：每条待复核项给最小上下文与候选解释，`SKILL.md` 要求 Agent
   要么对着页面图像判断，要么如实报为限制，不得凭印象补写。

这一步的收益是可测的：21 篇语料里 3 篇的整页丢失被它定位并修复；同时它保证"没漏"这件事有证据，
而不只是解析器自己的声明。详见 `references/CLOSURE.md`。

## 5. 最小调用示例

见 `examples/`：`make_example_pdf.py` 生成一份两页合成 PDF（首页含标题、摘要、编号章节与带线三列表格，
次页为双栏，且右栏顶部有与左栏正文同高的编号标题），`example_output.json` 是**用本次提交代码实际运行**
得到的输出节选（已标注为示意，非正式案例结果）。

```bash
python3 examples/make_example_pdf.py /tmp/example.pdf
python3 sci_parse.py /tmp/example.pdf --out /tmp/example-out
```

实际得到：`title` 正确、`sections` 为 `Abstract / 1 Layout / 2 Method / 2.1 Columns`、表格识别为 3×3、
两栏不串栏、`status=complete`、`quality.score=0.9889`。

## 6. 方法：三个决定行为的机制

1. **阅读顺序 = 全宽空带 XY-cut**。只有当某条 x 空带对区域内**每一行**都为空（栏缝）时才竖切，
   只有当某条 y 空带为空（通栏标题/图/表）时才横切。因此通栏图表不会打乱两栏正文，上一下二的不规则
   版面无需特例。栏缝判定用**正文词高众数**的 1.7 em 作上界——全角字形框高可达真实字号的 2 倍，
   用中位高会把 20.8 pt 的栏缝当成词间距，把右栏标题并进左栏正文。
2. **结构角色由几何推断，不依赖字体名**。Poppler-only 路径拿不到字号与字体，本实现用词框高度分布
   （按块计数的众数＝正文高）、相对行距、是否通栏、行内数字比例、CJK 字数等可测信号，判定标题
   （含「0 引言」这类两字编号标题）、作者、单位、摘要、题注、脚注、页眉页脚、参考文献。
   编号标题若与正文同高且紧贴其段落，靠「编号+短标签单独成块」规则阻止合并。
3. **多路径互证 + 逐块证据**。`pdftotext -bbox` 与 `pdftotext -layout` 是两条独立抽取路径，
   内容一致性（与顺序无关的多重集重叠）用于发现**内容丢失**；每块再用页内词表做来源校验
   （词的位置与文本必须能在该页原始词表中找到），不通过即记 `issues`，不静默修补。

不可逆或有歧义的判断一律不猜：公式字形无法解码则保留并标 `unreadable: true`；契约字段绑不上则
`not_available`；扫描页无 OCR 适配器则 `status=failed/partial` 并写明原因。

## 7. 实测表现（口径与来源见 `references/BENCHMARK.md`）

在 5 页**人工标注**（标注时未参考解析器）的评测页上，NFKC 归一化后比较三种条件；A、B 为不含本 Skill
的基线，只给纯文本：

| 指标 | 本 Skill | A：`pdftotext` | B：`pdftotext -layout` |
|-|-|-|-|
| 文本覆盖率（块级） | 0.737 | 0.696 | 0.778 |
| 块级匹配率 | 0.901 | 0.918 | 0.454 |
| 成对阅读顺序一致率 | 0.945 | 0.956 | 0.921 |
| 章节 F1 | **0.788** | 0.000 | 0.000 |
| 证据命中率 | **0.817** | 不产出 | 不产出 |

必须如实说明三件事：**纯文本覆盖率与块级匹配率上基线并不落后**（覆盖 0.778/0.696，匹配 0.918 对
0.901；`-layout` 的匹配率低到 0.454 是因为它把相邻段落并成大块），本实现的增益在结构（章节 F1 0.788
对 0）与可核验性（每块页码+bbox，命中率 0.817），不在字符数；**成对顺序一致率上基线 A 反而最高**
（0.956），该指标只比较已定位块首 5 个词的先后，对串栏并不敏感，因此这里不主张顺序优势；标注集仅
5 页 3 篇文献，不构成统计结论。

全量 21 篇自建语料（13 篇真实文献 + 8 篇合成压力样本）全部 `rc=0`，其中 18 篇 `complete`、3 篇
`partial`（均有 `issues` 说明原因）。合成样本字符错误率 0.001，公式召回 0.917。

## 8. 与现有方案的边界

* 相对 `pdftotext -layout`：多出结构（章节、表格、公式编号、题注）与逐块证据；不加 Skill 时，
  Agent 只能拿到按行拼接的纯文本，页码与块位置丢失。
* 相对 `pdfplumber` / `PyMuPDF`：本实现不依赖第三方 PDF 库与字体信息，只依赖 Poppler 的两个命令行；
  代价是拿不到字号，改用几何代理。
* 相对 MinerU / 版面模型类方案：本实现零模型、零下载、可在 900 s / 64 次模型请求预算内反复重跑，
  代价是不做 OCR、不识别图像内容。

## 9. 异常与降级

| 情况 | 行为 |
|-|-|
| 加密 PDF（无口令） | `status=failed`，`issues` 写 `encrypted`，不留半成品结果冒充成功 |
| 无文字层 / 扫描页 | 有 OCR 适配器则走 OCR 路由；无适配器则 `failed/partial`，`coverage.pages_by_route` 标明 |
| 字体无 Unicode 映射（有标点无汉字） | 探针识别 `cjk_text_layer_broken`，告警并降级，不把乱码当正文 |
| 截断/损坏 PDF | 保留已解析页的 `partial` 结果并在 `issues` 说明 |
| 非 PDF 输入 | 退出码 2 或 `status=failed`，不崩溃 |
| 重复块、跨页续接 | 块级去重并记录 `repairs`；跨页续接写 `continued_in` |
| 契约字段缺失 | 逐字段 `not_available` + 原因，覆盖率写入 `contract.coverage` |

## 10. 预算

10 页论文一次解析约 2–6 s，**0 次模型请求**；150 dpi 栅格化约占 0.3 s/页。任务整体是「一条命令 +
读 `result.json`」，无外部依赖、无网络、无临时状态残留（临时目录用后即删）。

## 11. 文件

`SKILL.md`（本文件）→ `README.md`（安装与复现）→ `references/METHOD.md`（算法细节）→
`references/CLOSURE.md`（证据闭合：墨水审计、质量门、复核队列）→
`references/BENCHMARK.md`（评测口径与数字）→ `docs/LIMITS.md`（实测失效模式）→
`examples/`（最小调用示例）→ `sciparse/`（实现）→ `tests/`（89 项）→ `tools/score.py`（自评分脚本）。

公开仓库：https://github.com/ffjjc/bohrium-challenge-skills/tree/main/reading-01-document-parsing-v2
