# 无脚本路径（FALLBACK）

仅在两种情况下使用：环境没有 `python`，或 `capabilities.json` 表明既无 `pdftotext` 也无 OCR 而材料是扫描件。目标不变：**每条结论都能回到原文的某一页某一段**，输出字段仍按 `case.json` 的契约。

## 1. 取得原文

1. 读 `case.json` 的语料字段，确定材料路径。
2. 有文本抽取工具（`pdf-text-tool`、`ocr-tool`、任意 PDF 阅读能力）时，逐页取文本；没有时用页面渲染工具看图识读，逐页记录。
3. 每页记录：页码、章节标题、段落序号。这就是手工版的 `blocks`，页码与段序必须与阅读顺序一致，供后续引用。

## 2. 建章节表

按出现的标题建表：`s1 | 1 | Introduction | p1 | 段落 3–5`。判定规则与 `SKILL.md` 第 6 节一致：编号标题、标准章节词、全大写标题算标题；图注、表头、页码不算。角色（method/results/…）按标题词判断，判断不了写 `unknown`，不要强行归类。

## 3. 写主张与引文

按 `references/FIELDS.md` 的 `notes` 结构写，唯一区别是锚点用页 + 段：

```json
{"id": "n3", "section": "s5", "state": "reported",
 "claim": "在 WMT 2014 EN-DE 上取得 28.4 BLEU",
 "numbers": [28.4],
 "evidence": [{"page": 8, "para": 2, "block": "p8.p2",
   "quote": "establishing a new state-of-the-art BLEU score of 28.4"}]}
```

要求：

- 引文逐字复制，含原文的引用标记与断词形态；OCR 文本在 `uncertainty` 标注“字符识别可能出错”。
- 一句一引；数字、单位、条件必须与引文完全一致。
- 作者推测（`may/might/suggest`）不得写成已证事实，用 `state: author_interpretation` 并写 `reason`。

## 4. 自查（替代 `audit.py`）

逐条回答，任一条为“否”就修改后再答：

1. 引文能否在指定页找到同样文字？（不能→改引或降级）
2. 主张里的每个数字与单位，是否都在该引文中出现？
3. 主张的增减方向、否定与否，是否与引文一致？
4. 语气是否强于原文？（`prove` 与 `suggest` 不可互换）
5. 是否把相关写成因果、把假设写成结论？
6. 章节归属是否等于引文所在章节？
7. `results/method/discussion/conclusion` 章节是否都有笔记？没有的，是否在 `uncertainty` 说明？
8. 卡片八个字段是否非空？缺失项是否写 `not_reported`？

## 5. 交付

按契约字段组装 `result.json`，并写出 `notes.md`（含结论—证据对照表）。`status` 取值：全部自查通过且材料完整 → `success`；存在 OCR 不确定性或缺页 → `partial`；材料不可读 → `undetermined`。

## 6. 与脚本路径的差别（交付时须知）

- 无 `blocks.json`，因此没有机器可复核的 `verified` 标记；证据可信度依赖人工核对。
- 无 `coverage.json`、`index.json`，覆盖与漏引检查靠第 4 节自查清单完成。
- 若环境随后可用脚本，把手工 `draft.json` 放入 `$WORK` 后执行 `verify` 与 `deliver` 即可获得全部机器检查。
