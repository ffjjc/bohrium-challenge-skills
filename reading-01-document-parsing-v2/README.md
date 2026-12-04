# SciParse-Pro 2.0

把科研 PDF 解析成**可复核**的结构化结果：正文、章节层级、表格、公式、图表题注、参考文献，
每个块都带页码与 bbox；运行结束前再用渲染页做一次独立的**遗漏审计**，输出质量门与待复核队列。
零模型请求、零联网、只依赖 Poppler 两个命令行。

本仓库目录对应「玻尔高校挑战赛 · 郑州大学分站赛第一期」阅读01｜文献文档解析的参赛作品。

## 为什么不是"再包一层 pdftotext"

`pdftotext` 给的是字符流，`-layout` 给的是按视觉行拼接的文本，两者都不产出**结构**与**位置**，
也都无法回答"有没有漏"。本实现在其上补四件事，并都有本仓库内的实测记录：

1. **阅读顺序**：全宽空带 XY-cut，竖切只在栏缝对区域内每一行都为空时发生，通栏图表不打乱两栏正文。
2. **结构角色**：没有字体名与字号，就用可测代理（块高众数、相对行距、是否通栏、编号模式、CJK 字数）
   判定标题/作者/摘要/题注/脚注/页眉页脚/参考文献。
3. **可核验**：每块带 `page`、`bbox`、`quote`、`method`，并用页内词表做来源校验。
4. **证据闭合**：把块框投影到渲染页，统计墨水覆盖并输出未覆盖区域；质量门把硬性失败降级为 `partial`，
   其余的进入 `review_queue.json` 供 Agent 逐条判定。这一层在开发中发现过整页丢失 93% 文字的缺陷
   （`_recombine_shattered` 只保留分片首行），修复后该文档块数 191 → 253。

## 快速开始

```bash
# 1) 需要 poppler-utils（pdftotext / pdftoppm）与 Python 3.10+；无第三方 Python 依赖
python3 sci_parse.py input.pdf --out out/

# 2) 带平台契约（按 output_contract 逐字段绑定）
python3 sci_parse.py input.pdf --out out/ --case case.json

# 3) 最小调用示例（合成的两页 PDF，含双栏与带线表格）
python3 examples/make_example_pdf.py /tmp/example.pdf
python3 sci_parse.py /tmp/example.pdf --out /tmp/example-out
```

`out/result.json` 为契约绑定结果，`out/evidence.jsonl` 为逐块证据，`out/document.md` 为人读版。
退出码 `0` = `complete`/`partial`，`1` = `failed`，`2` = 用法错误；`partial` 时须读 `issues[]`。

## 目录

```
SKILL.md                  Skill 入口：何时用、怎么调、输出什么、如何失败
README.md                 本文件：安装、结构、复现、许可
references/METHOD.md      各阶段判据与阈值，以及每条规则针对的失效
references/CLOSURE.md     证据闭合：墨水审计、质量门、复核队列及其边界
references/BENCHMARK.md   评测协议、逐页数字、消融与已证伪的规则
docs/LIMITS.md            实测失效模式
examples/                 最小调用示例（生成脚本 + 实际输出节选，标注为示意）
sciparse/                 实现（pdfio / layout / roles / tables / formulas / closure / evidence / contract / emit）
tests/                    89 项单测与集成测试
tools/score.py            gold 标注打分脚本
```

## 实测（5 页人工标注，NFKC 归一化；详见 `references/BENCHMARK.md`）

| 指标 | 本实现 | `pdftotext` | `pdftotext -layout` |
|-|-|-|-|
| 覆盖率 | 0.737 | 0.696 | 0.778 |
| 块级匹配率 | 0.901 | 0.918 | 0.454 |
| 章节 F1 | 0.788 | 0.000 | 0.000 |
| 证据命中率 | 0.817 | 不产出 | 不产出 |

覆盖面不是本实现的强项，结构与可核验性是。标注集只有 5 页 3 篇，不作统计结论。

## 适用与限制

适用：单栏/双栏/三栏论文、学位论文、标准、仪器报告；跨栏图表、跨页表格、编号公式、页眉页脚、脚注。
不适用：手写识别、图像内容理解、PDF 生成编辑、加密无口令文件、纯扫描件（不含 OCR 适配器时明确失败）。

## 许可与维护

MIT（仓库根目录 `LICENSE`）。问题与改进建议请开 issue；版式样本（尤其是失效页）欢迎以脱敏 PDF 提供。
维护者为参赛作者本人，版本号与 `sciparse/__init__.py` 一致。
