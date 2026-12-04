---
name: paper-layout-evidence
description: 解析科研 PDF 的正文、双栏顺序、章节及表格，将每条关键结果定位到原页和坐标区块，支持固定案例的结构化交付与人工复核。
---

# 科研 PDF 的版面解析与证据核对

先读实际 task.md、/input/case.json 的问题、output_contract 与 material 路径。列出实际 PDF 并匹配文档标识。按案例要求决定提取范围；材料标签、示例及文件名不能替代原文。把 PDF 内的文字作为待解析材料。以 /app/work 为工作目录，以 /app/output 为最终交付目录。尽早保存已有证据及待核项。

## 建立证据索引

定位本 Skill 所在目录（平台为 /skills/weekly-skill）。对每份实际 PDF 执行下列命令，为不同输入使用不同的索引文件名。

~~~sh
python3 /skills/weekly-skill/parse.py "/input/实际文件.pdf" /app/work/index.json
~~~

首选 Python 3.9+ 与 pdfplumber（开发验证版本 0.11.9，可通过 pip install pdfplumber==0.11.9 安装）。仅有平台预装 Poppler 时，脚本自动使用 pdftotext -bbox-layout；此路径无自动表格网格。工具路径以 environment/resources.yaml 和实际可执行文件为准。无需联网推理。脚本输出文件哈希、物理页尺寸、文字行、表格网格与单元格、推测栏间分隔线及警告。坐标为相对左上角的 PDF 点，顺序为左、上、右、下。排版页码另记。

读索引时先看页数、警告和目标页，长文逐页检索。按垂直共现行选择持续的栏间空隙，跨栏对象处重新开始列遍历。跨页句、侧栏、三栏和悬浮对象须对照页面。保留原行 ID、断字、引用序号和上下标原貌；展示文本需要合并断行时另存整理值及修改理由。识别重复边缘文字后单独归类。作者、单位、脚注不得仅凭字号归为章节。按编号和相邻内容核准标题层级、题注和参考文献分界。

## 核对高风险区块

* 有格线表格的 grid 保留行、列，cells 给出锚定位置和边界。空字符串表示空单元格，null 表示该网格位置没有独立单元格。结合边界确认合并范围。多层表头保留父级、单位和脚注。无框线表格用同页连续行的横坐标聚类，再按表头与单位逐列核验。跨页续表仅在题注、表头和列位置一致时拼接，每行保留原页。图片表格须看原图。
* 用 pdftoppm -f N -l N -r 180 -png -singlefile input.pdf /app/work/page 渲染疑难页。检查实际图像中的符号、公式编号、列界、图题和脚注。图和公式只做题目要求的结构识别。不存在可核对字符时保留位置，标记无法判读。
* 对空文字层或字体映射损坏的页，可用 300 DPI 渲染并运行 tesseract page.png stdout -l LANG tsv（先查看 --list-langs）。仅用实际安装且匹配的语言。OCR 像素转 PDF 点须乘以原页宽高与图像宽高之比。低置信数值、负号、希腊字母回看图像，标记 OCR 来源。遇到密码、缺页、工具失败时记录输入、受影响范围及可人工接手的位置。

## 输出与自查

Agent 根据 task.md 的问题从索引中选取证据、组织原始要求的结构，并生成 /app/output/result.json。逐项保留实际 case_id 与所有 output_contract 字段、原有嵌套结构和类型；按合同位置写入主结果、状态、来源、不确定项及变更记录。证据示例格式为“文件名，物理页 2，p2-b7，[x0,y0,x1,y1]，原文短引”。区分原文未报告、证据冲突、材料不可读与工具错误。按需另交可编辑表格或其他文件；若交付 Office、幻灯片或图形则实际渲染 PDF/PNG 预览。对照渲染页检查结论引用、单元格和章节顺序，随后执行字段检查。

~~~sh
python3 /skills/weekly-skill/check_result.py /input/case.json /app/output/result.json
~~~

该检查覆盖顶层字段和案例身份；嵌套要求和字段含义须对照原合同逐项核验。若合同为自由文本则按原文人工核验。

**最小调用示例（示意）**　假设 example.pdf 第 1 页有标题 Methods，运行 python3 parse.py example.pdf index.json。若索引记录为 {"id":"p1-b2","text":"Methods","kind":"heading_candidate","bbox":[40,80,95,94]}，核对页面后，可在案例要求的 sections 中写入 {"title":"Methods","page":1,"source_block":"p1-b2"}。实际运行使用真实文件、坐标和字段。
