# 语义守恒规则

判定标准：改写前后，同一句的"可核对命题集合"必须相同。`verify.py` 把每条规则实现为一次集合比较，违规即回滚。

## 一、七类可核对命题

| 类型 | 例子 | 判定方式 |
| --- | --- | --- |
| 数值 | `2.1`、`94.6%`、`P < 0.05`、`n = 3` | 归一化后多重集相等 |
| 单位 | `mg/mL`、`°C`、`mpH/min`、`倍` | 与数字绑定后逐一比对 |
| 引用与指针 | `[3,4]`、`(Zhang, 2021)`、`\cite{x}`、`Fig. 1a`、`式(2)` | 多重集相等，位置随主张走 |
| 公式 | `$\rho(T)$`、`\begin{equation}...\end{equation}` | 逐字相等（整块锁定） |
| 统计 | `significant`、`不显著`、`trend` | 规范化后计数相等 |
| 情态 | `may`、`suggest`、`demonstrate`、`prove` | 级别序列相等（见 `hedge-ladder.md`） |
| 因果 | `associated with`、`contribute to`、`cause` | 强度序列相等 |

## 二、允许的改动

以下是"看起来变了、实际没变"的情况，不应被判为违规：

1. **语序调整**：`HIF-1α was significantly increased in hypoxic cells` ↔ `In hypoxic cells, HIF-1α was significantly increased`。
2. **同义、同强度替换**：`suggest` ↔ `indicate`；`showed` ↔ `observed`；`associated with` ↔ `correlated with`（同为相关）。
3. **格式规范化**：`2.1- and 3.4-fold` → `2.1- and 3.4-fold`（空格调整）、`P<0.05` → `P < 0.05`。
4. **拆分与合并**：一句拆成两句、两句合一句，只要命题集合不变。
5. **删除纯套话**：`It is well known that`、`众所周知`、`in order to` 中的 `in order`。
6. **压缩重复**：同一意思在同一段出现两次，删去一次。

## 三、禁止的改动（会触发硬违规）

| 改动 | 违反 | 例子 |
| --- | --- | --- |
| 数值增删改 | `NUM` | `94.6%` → `about 95%`；补出原文没有的 `n = 3` |
| 单位或量级改写 | `UNIT` | `mM` → `μM`；`24 h` → `1 day`（除非原文如此） |
| 引用移位或改写 | `CIT` | `[6,7]` 从"与其他细胞系一致"挪到"机制未明" |
| 图表指针改写 | `XREF` | `Fig. 2c` → `Fig. 2b` |
| 公式改写 | `FORM` | `$R_0 + AT^2$` → `$R_0 + A T$` |
| 情态升/降级 | `HEDGE` | `may play` → `plays`；`suggest` → `demonstrate` |
| 因果升级 | `CAUS` | `associated with` → `caused by` |
| 否定丢失 | `NEG` | `did not differ` → `differed` |
| 范围扩大 | `SCOPE` | 删去 `in mice`、`in vitro`、`at 4 °C` |
| 量词改变 | `QUANT` | `most` → `all`；`some` → `many` |
| 比较方向反转 | `COMP` | `higher than` → `lower than` |
| 组别与数值错配 | `BINDING` | `Group A 94.6% / Group B 71.3%` 改为互换 |
| 研究状态升级 | `STAT`/`SCOPE` | "拟验证" → "已验证"；"示例" → "实验" |

## 四、边界情形

1. **`trend` / `tendency`**：属于弱化表述，有统计含义。原文有则保留，原文无则不能加。
2. **`partially`、`modestly`、`up to`**：程度限定，与数值同等级，不能删。
3. **`consistent with`**：既不是因果也不是统计，属于解释关系；改写成 `demonstrates` 会升级。
4. **否定范围**：`not all samples showed ...` 与 `all samples did not show ...` 不同，改写时保持否定词位置。
5. **条件句**：`if ... , ... may ...` 的条件与结论不能拆成两个断言。
6. **引用归属**：`X et al. [6] reported ...` 中若删除作者名，引用仍须紧跟该主张。

## 五、三类容易漏掉的改动（第三轮新增）

1. **比较方向**：`above/below`、`higher/lower`、`increase/decrease` 互换会反转结论。`exceeds` 与 `is higher than` 是同向改写，允许；`below` 改 `above` 不允许。校验按方向序列（gt/lt）比对，而非按词形。
2. **科研实体**：`Carta`、`Millie 2`、`HIF-1α`、`A549`、`WS2` 这类名称改一个字就是另一个对象。句首大写词不计入实体集，除非它是缩写或在本句别处也出现。
3. **范围普遍化**：把 `on a phone` 写成 `on any device`、把 `in mice` 写成 `in animals`、把 `this dataset` 写成 `all datasets`，都是把局部结论放大。新增 `any/all/every/always` 一律判为范围违规。

## 六、当无法判断时

- 保留原文最明确的表述，把疑问写进 `flags.json`。
- 不因为"读起来更顺"而改动一个承载数值、引用或限定的短语。
- 校验回滚的单元不要重复提交同一改写；换一种改法，或直接保留。
