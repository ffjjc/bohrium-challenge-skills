# Bohrium 高校挑战赛 · 科研阅读与学术写作 Skill 集

本仓库收录**玻尔高校挑战赛**（郑州大学分站赛第一期）中 6 道设有「GitHub 公开作品链接（+5 分）」赛题的参赛作品。每个目录是一个可被 Agent 直接加载的 Skill，均为**实际提交到比赛平台的版本**（逐字节取自提交包，不是重新整理的草稿）；已出分的标注分数，仍在评测队列的标注「待出分」。

题目共 10 道；其余 4 道（写作04 参考文献管理、写作08 引言写作、写作09 方法与实验、写作13 LaTeX）题面没有 GitHub 附加分条款，故未收录。

## 作品目录

| 目录 | 题号 · 赛道 | 赛题 | Skill | 平台评分 | 发布版本 |
|---|---|---|---|---|---|
| [`reading-01-document-parsing/`](reading-01-document-parsing/) | 阅读01 · 科研阅读 | 文献文档解析 | paper-layout-evidence | **56.67** | attempt 130279 |
| [`reading-03-literature-translation/`](reading-03-literature-translation/) | 阅读03 · 科研阅读 | 文献翻译 | SciTrans-Pro | 待出分 | attempt 141795（最新提交） |
| [`reading-10-structured-notes/`](reading-10-structured-notes/) | 阅读10 · 科研阅读 | 文献总结与结构化笔记 | SciNotes-Pro | **75** | attempt 134087 |
| [`reading-14-nanopublications/`](reading-14-nanopublications/) | 阅读14 · 科研阅读 | Nanopublication | NanoEvidence-Pro | **63** | attempt 138180 |
| [`reading-15-knowledge-graph/`](reading-15-knowledge-graph/) | 阅读15 · 科研阅读 | 文献知识图谱构建 | SciGraph-Pro | **64.33** | attempt 134091 |
| [`writing-02-academic-polishing/`](writing-02-academic-polishing/) | 写作02 · 学术写作 | 学术语言润色 | SciPolish-Pro | **75** | attempt 140306 |
| [`writing-02-academic-polishing-rule-first/`](writing-02-academic-polishing-rule-first/) | 写作02 · 学术写作 | 学术语言润色 | SciPolish-Pro（规则优先） | 待出分 | attempt 142515 |
| [`writing-02-academic-polishing-dual-channel/`](writing-02-academic-polishing-dual-channel/) | 写作02 · 学术写作 | 学术语言润色 | SciPolish-Pro（双通道） | 待出分 | attempt 142473 |

每个目录都自带 `SKILL.md`（用途、调用方式、输入输出、异常处理）、脚本与示例。评分为该题在平台上的历史最高分；标为「待出分」的是已提交、尚未返回分数的版本，出分后回填。版本与分数的对应关系见 [SCORES.md](SCORES.md)。

## 各作品说明

**paper-layout-evidence（阅读01）** 解析科研 PDF 的正文、双栏顺序、章节与表格，把关键结果定位到原页与坐标区块，支持固定案例的结构化交付与人工复核。入口 `python3 parse.py`。

**SciTrans-Pro（阅读03）** 证据对齐的科学翻译：锁定术语表、保护数字/单位/引文/公式，逐条机械校验后只修复高风险片段，输出译文、术语表与校验记录。入口见 `SKILL.md`。

**SciNotes-Pro（阅读10）** 从论文原文生成可核对的结构化笔记：章节角色识别、分层总结、结论—证据绑定、确定性与语义一致性审查，按 `case.json` 的 `output_contract` 交付 `result.json`。入口 `python3 scripts/run.py prepare/verify/deliver`。

**NanoEvidence-Pro（阅读14）** 把论文拆成原子断言，逐条绑定最小充分证据片段（页码与块号定位），语义核验后导出四图纳米出版物（TriG + JSON）与契约化结果。入口 `python3 scripts/run.py auto`。

**SciGraph-Pro（阅读15）** 证据锚定、条件感知的跨篇知识图谱：确定性抽取 + 模型裁决双通道，逐字证据，限定槽（条件/数值/单位/否定/情态），保守跨篇对齐、冲突检测与有界纠错，10 类查询、GraphML/JSON-LD 导出与增量更新。入口见 `SKILL.md`。

**SciPolish-Pro（写作02）** 保真润色：锁定数值、单位、引用、公式、情态与因果强度，输出成稿、逐条修改记录、术语表、保真核对表与质量报告。入口 `python3 scripts/run_all.py`。该题另有两个并列版本：`-rule-first` 默认由确定性规则完成修正，模型可覆盖；`-dual-channel` 把确定性通道与模型通道分开、共用同一套不变量校验，入口 `python3 polish.py`，并带可在包内复跑的 9 条合成基准 `polish.py bench`。三者均已提交，后两者待出分。

## 共同设计原则

- **证据先于结论**：关键结论绑定原文位置与原文片段，可逐条回查，不以常识补全。
- **机械校验优先**：能由脚本判定的（引文是否真在原文、数字是否一致、字段是否齐全、单位是否守恒）不交给模型判断。
- **诚实的状态表达**：结果区分 `success / partial / unable / rejected`；未报告与无法判断项显式保留；冲突保留双方来源，不取平均。
- **可独立运行**：以 Python 3.8+ 标准库为主，不依赖作者本地路径、私有数据或手工步骤；依赖缺失时降级而非崩溃。

## 运行方式

各作品的输入形态不同（PDF、Markdown、JSON 案例包），调用命令与参数见各自目录的 `SKILL.md`「快速开始」一节。通用前提只有一个：Python 3.8+。

## 目录约定

```
<work>/
  SKILL.md              Skill 入口：用途、契约、流程、异常处理
  README.md             使用说明（部分作品）
  scripts/ 或 包目录     实际执行的脚本
  docs/ references/    规则、字段、限制说明（部分作品）
  examples/            最小调用示例（合成数据，标明为示例）
  tests/               自检用例（部分作品）
```

## 说明与边界

- 示例数据均为**合成示意**，不代表任何正式案例结果；本仓库不含赛题正式答案、平台测试案例或评审记录。
- 不转载论文全文；示例中的材料名与数值仅用于演示字段与接口。
- 各作品的适用范围与已知限制写在其 `SKILL.md` 与 `docs/` 中，二次开发前请先读。

## 许可

代码与文档以 [MIT](LICENSE) 发布；引用的第三方论文、数据集归原作者所有，详见 [NOTICE.md](NOTICE.md)。
