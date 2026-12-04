# CelGraph · 断言格知识图谱（阅读15 新思路作答）

同题的另一条路线：**不先建实体表，先建句子框架**。框架（主语 / 谓词 / 宾语 / 数值 / 条件 / 对照 / 极性 / 强度）是主产物，图谱节点与边是它的投影，因此每条边都能回到具体子句。

## 一条命令

```bash
python3 <skill-root>/run.py            # /input -> /app/work -> /app/output
```

`parse → extract → frames → coverage → deliver`，纯标准库、无模型调用、无网络，两篇论文约 1 秒。

## 与实体表路线的三点差别

| 差别 | 实体表路线 | 本作品 |
|---|---|---|
| 对齐 | 相似度阈值决定合并/不合并 | 头名词 + 修饰语集合：真子集 → `part_of` 边（样本属同一材料家族但不合并） |
| 矛盾 | 边级 `conflicts[]` 标记 | 只在「主语头名词 / 谓词 / 宾语头名词」格节点内判矛盾，区分 `conflict` 与 `condition_split` |
| 查询 | 按图遍历邻居/路径 | 由框架生成 5 类问题（定量、比较、机制、跨篇、缺口），无答案时写明 `why` |

## 实测（两篇样例材料）

| 材料 | 断言框架 | 其中定量 | 层级边 | 引文逐字回查 | 问题数 |
|---|---|---|---|---|---|
| 光催化制氢（2 篇） | 9 | 2 | 5 | 9/9 | 4 |
| 序列标注（2 篇） | 3 | 3 | 2 | 3/3 | 5 |

定量断言示例：`Pt/anatase TiO2 —outperforms→ Degussa P25`，数值 `1200 umol g-1 h-1`，条件 `300 W Xe lamp with a 420 nm cutoff filter`；层级判定示例：`anatase TiO2 ⊂ TiO2`（`part_of`，不合并）、`Degussa P25` 与 `P25` 记为 `undecided`。

## 目录

```
SKILL.md              技能说明（设计、契约、自检、限制）
run.py                单一入口（阶段隔离 + 失败回退）
main.py               兼容入口，等价于 run.py
schema.json/.md       实体类型、关系类型、限定槽
scripts/parse_input.py   解析 case / manifest / 两篇段落
scripts/extract_auto.py  类型化提及（共享的确定性抽取基线）
scripts/frame.py         句内框架、数值与条件判定、极性与强度
scripts/lattice.py       层级对齐 + 断言格
scripts/answer.py        问题生成与带证据回答
scripts/cel.py           框架/对齐/格/问答一次成文
scripts/coverage.py      13 类实体 + 15 类关系的覆盖矩阵
scripts/deliver.py       契约投影 + graph-report.md
scripts/bundle_check.py  包内一致性自检
```

## 限制

只处理已线性化的正文段落；谓词线索为 14 组封闭表，表外退回定性；数值只认「数字 + 单位/指标词」显式共现，不推断隐含换算；层级判定只在共享头名词的实体对之间进行，其余同指需人工复核并列入 `undecided`。
