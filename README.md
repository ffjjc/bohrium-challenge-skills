# Bohrium 高校挑战赛 · 科研阅读与学术写作 Skill 集

本仓库收录 **玻尔高校挑战赛**（郑州大学分站赛第一期）中 6 道设有「GitHub 公开作品链接（+5 分）」赛题的参赛作品。每个目录是一个可被 Agent 直接加载的 Skill：纯文本、纯 Python 标准库为主，无网络依赖，可独立复用。

题目共 10 道，其中 6 道的题面明确给出 GitHub 公开作品附加分条款；本仓库收录的正是这 6 道（其余 4 道题面未设该条款，故未纳入）。

## 作品目录

| 目录 | 题号 · 赛道 | 赛题 | Skill | 功能 | 入口 |
|---|---|---|---|---|---|
| [`reading-01-document-parsing/`](reading-01-document-parsing/) | 阅读01 · 科研阅读 | 文献文档解析 | `sciparse-pro` | 把科研 PDF 解析成结构化、可回查的 JSON：阅读顺序、章节、表格、公式、参考文献；支持单/双/三栏版式与缺失文本层 | `python3 sci_parse.py INPUT.pdf --out OUTDIR` |
| [`reading-03-literature-translation/`](reading-03-literature-translation/) | 阅读03 · 科研阅读 | 文献翻译 | `scitrans-pro` | 证据对齐的科学翻译：锁定术语表、保护数字/单位/引文/公式，机械校验后只修复高风险片段 | `python3 sci_trans.py prepare --case examples/case.json --work /app/work` |
| [`reading-10-structured-notes/`](reading-10-structured-notes/) | 阅读10 · 科研阅读 | 文献总结与结构化笔记 | `scinotes-pro` | 从论文原文生成可核对的结构化笔记：章节角色、分层总结、结论—证据绑定、契约化 `result.json` | `python3 scripts/run.py prepare/verify/deliver` |
| [`reading-14-nanopublications/`](reading-14-nanopublications/) | 阅读14 · 科研阅读 | Nanopublication | `nanoevidence-pro` | 把论文拆成原子断言，逐条绑定最小充分证据片段，导出四图纳米出版物（TriG + JSON） | `python3 scripts/run.py auto` |
| [`reading-15-knowledge-graph/`](reading-15-knowledge-graph/) | 阅读15 · 科研阅读 | 文献知识图谱构建 | `scigraph-pro` | 证据锚定、条件感知的跨篇知识图谱：确定性抽取 + 模型裁决、限定槽、冲突检测、10 类查询、增量更新 | `python3 run.py` |
| [`writing-02-academic-polishing/`](writing-02-academic-polishing/) | 写作02 · 学术写作 | 学术语言润色 | `sci-polish-pro` | 保真润色：锁定数值/单位/引用/情态/因果强度，输出成稿、逐条修改记录、术语表与保真核对表 | `python3 scripts/run_all.py --case ... --task ... --work WORK` |

每个目录都自带 `SKILL.md`（用途、调用方式、输入输出、异常处理）、脚本与示例；通用约定见下。

## 共同设计原则

- **证据先于结论**：关键结论都绑定原文位置与原文片段，可逐条回查，不以常识补全。
- **机械校验优先**：凡是能由脚本判定的（引文是否真在原文、数字是否一致、字段是否齐全、单位是否守恒）都不交给模型判断。
- **诚实的状态表达**：结果区分 `success / partial / unable / rejected`，未报告与无法判断项显式保留，冲突不取平均。
- **可独立运行**：Python 3.8+ 标准库为主，不依赖作者本地路径、私有数据或手工步骤；缺失依赖时降级而非崩溃。

## 快速试跑（以知识图谱为例）

```bash
cd reading-15-knowledge-graph
python3 run.py --input /path/to/input --work /tmp/work --out /tmp/output
# 产物：result.json / graph.graphml / graph.jsonld / graph-report.md / metrics.json
```

各作品的输入形态不同（PDF、Markdown、JSON 案例包），具体见各目录 `SKILL.md` 的「快速开始」。

## 目录约定

```
<work>/
  SKILL.md              Skill 入口：用途、契约、流程、异常处理
  README.md             使用说明（部分作品）
  scripts/ 或 包目录     实际执行的脚本
  docs/                规则、字段、限制说明（部分作品）
  examples/            最小调用示例（合成数据，标明为示例）
  tests/               自检用例（部分作品）
```

## 说明与边界

- 示例数据均为**合成示意**，不代表任何正式案例结果；本仓库不含赛题正式答案。
- 不转载论文全文；示例中出现的材料名、数值仅用于演示接口与字段。
- 各作品的适用范围与已知限制写在其 `SKILL.md` 与 `docs/` 中，请先读再做二次开发。

## 许可

代码与文档以 [MIT](LICENSE) 许可发布；引用到的第三方论文、数据集仍归原作者所有，见 [NOTICE.md](NOTICE.md)。

## 版本说明

- 各目录收录的是该作品在本地工作区中的**最新版本**，与提交给赛题平台的打包版本同源；文件清单与逐文件哈希见每个目录内各自的 `MANIFEST.json`（若有）与提交记录。
- 若某个赛题先后提交过多个版本，本仓库只保留最新一版，不为每题保留历史版本。
- 本仓库不包含赛题平台提供的原始论文、固定测试案例、平台评分或评审记录。

