# 实体对齐复核指令（模块4/创新A）

脚本 `align.py` 已生成 `align_signals.json`（候选对+四信号）与初步 `alignments.json`。你只需复核 `decision` 为 `undecided` 或 `conflict` 的候选对，必要时改写 `alignments.json`。

## 复核步骤

1. 读 `align_signals.json` 中 `undecided`/`conflict` 候选对；对每对读两个实体在 `entities.json` 中的 `sources[].quote`（原文上下文）。
2. 逐条回答四问：
   - **类型**是否一致？（不一致→必须 distinct）
   - **别名/全称缩写**是否同指？（是→合并的强信号）
   - **上下文语义**是否指同一对象？（学科含义、定义句）
   - **邻接结构**是否相似？（共享的方法/材料/指标邻居）
3. 判定（与 `schema.md` 对齐）：
   - `merged`：证据充分同指（类型一致 + 别名或上下文/邻域强一致）。
   - `distinct`：同名但**不同对象/不同版本/不同晶型/不同样本**（在 rationale 写明"为什么不能合并"）。
   - `conflict`：同名同指候选，但数值/条件/结论相互矛盾（交给冲突检测）。
   - `undecided`：证据不足，保留独立 id。

## 纪律

- 不强迫每个别名合并；不同型号/晶型/样本/材料成分**绝不合并**。
- 每个决定写 `basis.rationale` 与 `basis.evidence`（回引原文 quote）。
- 保持 `alignments.json` 结构不变，只改 `decision`/`basis`/`confidence`。
