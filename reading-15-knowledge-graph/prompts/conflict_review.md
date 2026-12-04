# 冲突复核与局部纠错指令（模块8/创新C）

脚本 `detect_conflict.py` 已生成 `conflicts.json`。按风险从高到低复核，做**局部修订**（有限次），不整体重建图谱。

## 复核步骤

对每个冲突，先判断**根因**：

1. 是否来自**实验条件/研究对象/方法版本/比较基准不同**？
   → 是：`resolution=kept_distinct`，在 `evidence` 中写明差异，**不改数据**。
2. 是否**同名异实体**被错误合并？
   → 是：把 `alignments.json` 该组 `decision` 改为 `distinct`，reason 写明。
3. 是否**证据不支持该关系**（quote 回查失败/只同现）？
   → 是：删除或降级该关系（`evidence_strength=implied` 或删除），记 `changes.json`。
4. 是否**方向错误/类型冲突/重复节点边**？
   → 是：修正对应字段或去重，记 `changes.json`。
5. 是否**数值/单位不一致且无法用条件解释**？
   → 是：`resolution=pending`，保留双方来源，不选边。
6. 是否**因果与相关混淆**？
   → 是：改 `predicate`/`statistical_type`（affects→correlates 等），记 `changes.json`。

## 纪律

- 无法解释的矛盾**保留来源并标记待核验**，不擅自选一方为真。
- 不因多数论文报告某结果就删除其他论文的负面发现。
- 所有修正写入 `/app/work/changes.json`：`[{"step":"conflict_fix","kind":"...","item_id":"...","from":...,"to":...,"reason":"..."}]`。
- **最大修订次数**：≤8 次关系/对齐改动；超出则停止，把未解决项留作 `uncertainty`。
