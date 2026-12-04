# SciNotes-Pro（候选 Skill）

从 PDF/文本型论文生成**可核对**的结构化笔记与契约化 JSON 结果。入口文档是 `SKILL.md`，本文件只补充工程信息。

## 快速开始

```bash
S=$(pwd)/scripts
python $S/run.py prepare --input /input --work /app/work   # 解析 + 章节 + 阅读材料包
# 读 /app/work/reading_pack.md，写 /app/work/draft.json
python $S/run.py verify  --work /app/work --input /input   # 绑证据 + 审查 + 自动修订
python $S/run.py deliver --work /app/work --input /input   # 契约适配 + 交付自检
```

每个阶段只打印“下一步该做什么”；非零退出码含义：`2` 输入缺失、`3` 有待修订项、`4` 契约字段无值、`5` 自检未通过。

## 目录

```
SKILL.md            入口：流程、规则、降级、示例
FALLBACK.md         无脚本环境的纯模型流程
scripts/            sncommon.py 公共库 + 12 个阶段脚本
references/         FIELDS / ANCHORS / CHECKS / DEGRADE
examples/           一次真实运行的草稿、结果与可读笔记
```

## 脚本一览

| 脚本 | 作用 | 主要产物 |
|-|-|-|
| `capabilities.py` | 探测 python/pdftotext/OCR 与材料 | `capabilities.json` |
| `extract.py` | PDF/文本抽取、断词合并、扫描件检测 | `pages.json` |
| `layout.py` | 栏检测、阅读顺序、页眉页脚、段落与图注 | `blocks.json` |
| `outline.py` | 章节树、角色、编号异常 | `outline.json` |
| `coverage.py` | 阅读材料包、覆盖账本 | `reading_pack.md` `coverage.json` |
| `evidence.py` | 引文核验、锚点回填、反向索引 | `notes.json` `index.json` |
| `audit.py` | 15 类一致性检查、语义审查清单 | `audit.json` `review_checklist.md` |
| `repair.py` | 自动修复 + 定点修订简报 | `repairs.json` `repair_brief.md` |
| `contract.py` | 契约发现与结果组装 | `output/result.json` `notes.md` |
| `check.py` | 交付前 14 项自检 | 控制台与返回码 |
| `run.py` | 三阶段编排 | — |
| `sncommon.py` | 归一化、数值、词表、标题判定 | — |

## 测试

```bash
python tests/run_tests.py          # 23 个用例
```

端到端用例需要 `benchmarks/papers/P1-attention-1706.03762.pdf`，缺失时自动跳过。

## 约束

- 仅标准库；Windows 与 Linux 均可；不写绝对路径；不访问网络。
- 单文件 ≤500 KB、总量 ≤2 MB、文件数 ≤50。
- 输出字段完全由 `case.json` 的契约决定，不硬编码任何本机样例字段名。
