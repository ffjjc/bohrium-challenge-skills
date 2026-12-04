# 样例与实际产出

本目录不含预生成的结果文件，避免把「某次运行的输出」误当成技能能力。两个样例材料在仓库外的评测里各跑一遍即可复现：

```bash
# 需要两个目录：入参与可写工作区
python3 <skill-root>/run.py --input /path/to/case_dir --work /tmp/work --out /tmp/out
```

产出落在 `--out`：

| 文件 | 内容 |
|---|---|
| `result.json` | 契约形状结果：`graph{nodes,edges}`、`frames[]`、`lattice[]`、`alignments[]`、`queries[]`、`uncertainty[]`、`evidence{}`、`type_coverage` |
| `graph-report.md` | 人工复核版：断言表（强度/数值/条件/极性/来源）、格状态、逐条问答与引文、词表覆盖 |

## 一次真实运行的片段（光催化材料，两篇）

```
f5  Pt/anatase TiO2 --outperforms--> Degussa P25
    strength=quantified  measure=1200 umol g-1 h-1
    conditions=[300 W Xe lamp with a 420 nm cutoff filter]  polarity=positive
f9  Molybdenum disulfide --outperforms--> P25
    strength=comparative  measure=None  conditions=[6 h of irradiation]  polarity=negative

l5  tio2 / outperforms / p25        -> consistent
l9  disulfide / outperforms / p25   -> consistent

q1 quantified  found=True   （列出全部带数值的断言及其条件）
q5 gap         found=False  why=比较类断言均报告了数值
```

`f9` 的 `polarity=negative` 来自原句的 `did not outperform`，会被 `lattice` 计入 `polarity_conflict` 判定的输入；`l5` 与 `l9` 是两个不同节点，因此不会被当成矛盾——这正是「同术语不代表同一样品」的落地方式。
