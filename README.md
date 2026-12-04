# Bohrium 高校挑战赛 · 科研阅读与学术写作 Skill 集

本仓库收录**玻尔高校挑战赛**（郑州大学分站赛第一期）中 6 道设有「GitHub 公开作品链接（+5 分）」赛题的参赛作品，共 15 个目录。每个目录都是一个可被 Agent 直接加载的 Skill：纯文本与 Python 标准库为主、无网络依赖、可独立复用。部分题目提交了不止一条技术路线，按「主版本 + 变体」并列，评分以平台结果为准。

题目共 10 道；其余 4 道（写作04 参考文献管理、写作08 引言写作、写作09 方法与实验、写作13 LaTeX）题面没有 GitHub 附加分条款，故未收录。

## 作品目录

| 题目 | 目录 | 版本定位 | 入口 | 平台状态 |
|---|---|---|---|---|
| 阅读01 文档解析 | [`reading-01-document-parsing/`](reading-01-document-parsing/) | 38 文件完整版：`sci_parse.py` + `sciparse/` 包（版式/表格/公式/参考文献/一致性）+ 6 个测试 | `python3 sci_parse.py` | 待出分（142930）；历史最高 56.67（130279，早期三文件版） |
| 阅读01 | [`reading-01-document-parsing-v2/`](reading-01-document-parsing-v2/) | 证据闭合变体：完整版 + `sciparse/closure.py`（像素级遗漏审计、质量门、复核队列）+ `tests/test_closure.py` | `python3 sci_parse.py` | 待出分（142979） |
| 阅读03 文献翻译 | [`reading-03-literature-translation/`](reading-03-literature-translation/) | SciTrans-Pro：术语锁定、数字/单位/引文保护、机械校验后定向修复 | 见 `SKILL.md` | 待出分（141795） |
| 阅读10 结构化笔记 | [`reading-10-structured-notes/`](reading-10-structured-notes/) | SciNotes-Pro 主版本 | `python3 scripts/run.py` | 历史最高 **75**（134087） |
| 阅读10 | [`reading-10-structured-notes-v3-evidence/`](reading-10-structured-notes-v3-evidence/) | 证据优先变体：`evidence.py`/`coverage.py`/`repair.py`，含 `EVIDENCE.md` 与注入/过度标记审计 | `scripts/run.py` | 待出分（142875） |
| 阅读10 | [`reading-10-structured-notes-v4-kb/`](reading-10-structured-notes-v4-kb/) | 知识库变体：在 v3 上增加 `kb.py`/`ask.py`/`compare.py`，支持成篇笔记的可查询化 | `scripts/run.py` | 待出分（142877） |
| 阅读14 Nanopublication | [`reading-14-nanopublications/`](reading-14-nanopublications/) | NanoEvidence-Pro 主版本 | `python3 scripts/run.py auto` | 历史最高 66（131893，提交包未留存）；已发布 63（138180） |
| 阅读14 | [`reading-14-nanopublications-claimnet/`](reading-14-nanopublications-claimnet/) | 断言网络变体：`graph.py`/`link.py`/`salience.py`/`audit.py` + 受控词表 | `scripts/run.py` | 待出分（142808） |
| 阅读14 | [`reading-14-nanopublications-decompose/`](reading-14-nanopublications-decompose/) | 分解优先变体：聚焦 `atomize.py`/`bind.py`/`claimgen.py`，不建图 | `scripts/run.py` | 待出分（142811） |
| 阅读15 知识图谱 | [`reading-15-knowledge-graph/`](reading-15-knowledge-graph/) | SciGraph-Pro 主版本：双通道 + 逐字证据 + 限定槽 + 保守对齐 | 见 `SKILL.md` | **64.33**（134091） |
| 阅读15 | [`reading-15-knowledge-graph-verified/`](reading-15-knowledge-graph-verified/) | 同思路深化：新增词表覆盖矩阵（13 实体/15 关系三态）与最小证据核验 | `python3 run.py` | 待出分（142964） |
| 阅读15 | [`reading-15-knowledge-graph-celgraph/`](reading-15-knowledge-graph-celgraph/) | 换思路重做：句子框架为主产物、图谱为投影；头名词层级对齐、断言格判矛盾 | `python3 run.py` | 待出分（142970） |
| 写作02 语言润色 | [`writing-02-academic-polishing/`](writing-02-academic-polishing/) | SciPolish-Pro 主版本：保真润色，锁定数值/引用/公式/情态 | `python3 scripts/run_all.py` | **75**（140306） |
| 写作02 | [`writing-02-academic-polishing-dual-channel/`](writing-02-academic-polishing-dual-channel/) | 双通道变体：根目录 `polish.py` + `scripts/` 13 模块（诊断→策略→合成→自检） | `python3 polish.py` | 待出分（142473 或 142515） |
| 写作02 | [`writing-02-academic-polishing-rule-first/`](writing-02-academic-polishing-rule-first/) | 规则优先变体：全部逻辑在 `scripts/`，以守恒规则表驱动改写 | `python3 scripts/run_all.py` | 待出分（142473 或 142515） |

「待出分」表示该 attempt 已提交、仍在平台队列；「历史最高」为该题已出分记录中的最好成绩。逐 attempt 的明细见 [SCORES.md](SCORES.md)。

## 各题与版本说明

**阅读01（论文文档解析）** 把科研 PDF 解析成结构化、可回查的 JSON：阅读顺序、章节、表格、公式、参考文献，并对缺失文本层与版式异常给出降级路径。38 文件版本把解析拆成 `sciparse/` 下的独立模块（`layout`/`tables`/`formulas`/`refs`/`consistency`/`contract`/`emit`），配套 6 组测试与 `tools/score.py` 自评脚本。早期三文件版本（`parse.py`）曾拿到 56.67 分，现已被完整版取代，`parse.py` 不再存在于本目录。

v2 变体补的是「证据的第三层」。块级证据只能证明「读到的字是原文」，不能证明「原文的字都读到了」：一页可能所有块都可溯源、`evidence_ratio = 1.0`，但实际只输出了 7% 的内容。`closure.py` 因此加入渲染页比对——复用表格检测已渲染的 150 dpi 灰度图，按 6 px 网格判定墨水覆盖，把未覆盖的墨水区做连通域分析并输出坐标，再配合质量门与复核队列把「漏读」变成可定位的条目。变体另含 `tests/test_closure.py` 与 `references/CLOSURE.md`。

**阅读03（文献翻译）** 证据对齐的科学翻译：术语表先行、数字/单位/引文/公式全部加锁，逐条机械校验后只对高风险片段做定向修复，输出译文、术语表与校验记录。

**阅读10（结构化笔记）** 从原文生成可核对的分层笔记，结论与证据绑定，按 `case.json` 的 `output_contract` 交付。v3-evidence 把「证据是否充分」提到一等公民（覆盖率、注入检测、过度标记检测）；v4-kb 在其上加了知识库层，使成篇笔记可被提问与对照。

**阅读14（Nanopublication）** 把论文拆成原子断言并绑定最小充分证据，导出四图纳米出版物。claimnet 变体在 `nanoev/` 中增加 `graph.py`/`link.py`/`salience.py`/`audit.py` 与受控词表；decompose 变体的同目录下没有这几个模块，只有 `atomize.py`/`bind.py`/`claimgen.py` 一类分解与绑定模块，用于对照「加建图结构是否带来增益」。

**阅读15（知识图谱）** 三个版本对应两条路线。主版本与 verified 版沿用双通道（确定性抽取 + 有界模型精修），verified 版补上覆盖矩阵与最小证据；celgraph 版换掉表示层——句子框架（主语/谓词/宾语/数值/条件/极性/强度）为主产物，图谱是投影，对齐用「同头名词 + 修饰语真子集 → `part_of`」替代阈值合并，矛盾只在断言格节点内判定。

**写作02（学术语言润色）** 保真润色：锁定数值、单位、引用、公式、情态与因果强度，输出成稿、逐条修改记录、术语表与保真核对表。dual-channel 把「诊断」与「改写」分成两条通道；rule-first 以守恒规则表驱动，先判可否改，再决定改法。

## 共同设计原则

1. **逐字证据**：任何断言都要能回到原文片段，引文回查失败的不留在结果里。
2. **条件感知**：数值必须带指标、单位与测量条件；条件不同的结果并列而不合成。
3. **保守对齐**：宁可不合并，也不把同术语的不同样品当成同一对象；不确定项显式记为 `undecided`。
4. **契约优先**：按赛题 `output_contract` 交付 `result.json`，字段缺失时按别名映射到真实内容。
5. **可降级**：单一入口 + 阶段容错，任一阶段失败仍产出契约形状的结果，`status` 与 `status_reason` 说明真实状态。

## 运行方式

多数作品提供单一入口（`run.py` 或 `scripts/run.py`），在赛题镜像中默认读 `/input`、写 `/app/work` 与 `/app/output`；本地运行可显式传参：

```bash
python3 run.py --input /path/to/case --work /tmp/work --out /tmp/out
```

各目录 `SKILL.md` 写明该作品的输入契约、输出契约、阶段流程与异常处理；`README.md`（若存在）给出结构说明与限制。

## 目录约定

```
<作品目录>/
  SKILL.md          技能说明（用途、调用、契约、自检、限制）
  README.md        结构说明（部分作品）
  GITHUB_URL.txt   该作品公开链接（提交时附带，第一行为仓库目录地址）
  run.py | scripts/  入口与模块
  references/ | docs/ | examples/  规则、字段、示例
```

## 说明与边界

- 各 Skill 处理的**原始论文与数据集不在本仓库内**：原材料由赛题平台提供，版权归原作者或出版方；本仓库只含处理这些材料的代码与规则。
- 示例目录中的段落与数值为**合成**内容，用于演示输入输出格式，不是论文原文，也不是赛题答案。
- 仓库不含访问令牌、账号凭据、个人信息或本机绝对路径。
- 同一题目的多个目录是**并列的技术路线**，不是同一作品的迭代备份；各目录自带 `GITHUB_URL.txt` 指向自身。

## 许可

MIT，见 [LICENSE](LICENSE)。第三方材料与不含内容的声明见 [NOTICE.md](NOTICE.md)。
