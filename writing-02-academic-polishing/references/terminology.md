# 术语与缩写管理

## 一、建立术语表的顺序

1. 案例提供术语表（`case.json` 的 `glossary`/`terms`，或 `task.md` 表格）→ 直接采用，记为 `case`。
2. 原文作者自洽的定义（`X (Y)` 首次出现）→ 采用，记为 `manuscript`。
3. 模型推断 → 只在无前两者时使用，并在 `uncertainties` 标注。

冲突时不自动裁决：正文保持原样，把两个候选与出处写入 `flags.json`。

## 二、首次出现与缩写

```
hypoxia-inducible factor 1α (HIF-1α) ... 此后统一 HIF-1α
```

- 全称与缩写同时出现一次即可；摘要与正文可各定义一次（视期刊要求）。
- 缩写首次出现在标题时，摘要需重新定义。
- 已通用缩写不必展开：DNA、RNA、ATP、PCR、siRNA、P值。
- 不要在改写中把缩写替换成全称（会破坏术语一致性），除非首次出现位置缺失。

## 三、一名一形

| 概念 | 只能选一个 | 不要混用 |
| --- | --- | --- |
| 表达水平 | expression level / 表达水平 | expression abundance / 表达量 |
| 敲低 | knockdown / 敲低 | knock-down / 敲降 |
| 上调 | up-regulated / 上调 | upregulated |
| 体内 | in vivo | in-vivo |
| 单细胞 | single-cell | single cell |

`diagnose.py` 会在全文范围检查这些成对写法；发现混用后统一为出现次数更多、或任务指定的形式。

## 四、相似但不同的概念

改写时不能因为"读起来顺"而互换：

| A | B | 差别 |
| --- | --- | --- |
| expression level | expression activity | 表达量 vs 活性 |
| knockdown | knockout | 降低 vs 敲除 |
| correlation | causation | 相关 vs 因果 |
| sensitivity | specificity | 灵敏度 vs 特异度 |
| precision | accuracy | 精密度 vs 准确度 |
| in vitro | ex vivo | 体外培养 vs 离体组织 |
| incidence | prevalence | 发病率 vs 患病率 |
| stored | preserved | 保存方式不同 |

## 五、符号与命名

- 基因/蛋白：人类基因斜体大写（*HIF1A*），蛋白正体（HIF-1α）；小鼠基因首字母大写（*Hif1a*）。原文如未区分，不擅自改动，只做一致性提示。
- 单位与变量：变量斜体（*T*、*R*₀），单位正体（K、mΩ）；原文混排时按首次出现统一。
- 仪器与试剂：保留厂商写法（Seahorse XF96、TRIzol、RPMI-1640），不改大小写与连字符。

## 六、英美拼写

- 按原文主导形式统一（统计 `-ize`/`-ise`、`color`/`colour`、`analyze`/`analyse`）。
- 期刊有指定时以期刊为准；无法判断时保持原文，不全面替换。
- 中文稿件中的英文术语按同一规则。

## 七、术语表输出

`glossary.tsv` 列：`source`、`target`、`abbrev`、`origin`、`note`。`result.json` 的 `glossary` 字段为其结构化版本。至少覆盖：核心概念、缩写、仪器/材料名、统计符号。
