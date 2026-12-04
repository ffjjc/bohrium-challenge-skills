# 情态阶梯与因果强度

改写中最容易出错、也最容易被评审抓住的两件事：把"可能"写成"证明"，把"相关"写成"因果"。本表给出可比对的级别，同级可换，跨级不可。

## 一、情态五级

| 级别 | 含义 | 英文 | 中文 |
| --- | --- | --- | --- |
| 0 | 推测 | may, might, could, possibly, perhaps, potentially, it is possible that | 可能、或许、也许、或可 |
| 1 | 提示/倾向 | suggest, indicate, imply, appear to, seem to, be likely to, tend to | 提示、似乎、倾向于、有望 |
| 2 | 观察 | show, observe, find, detect, report, we report | 显示、表明、观察到、发现、报道 |
| 3 | 证实 | demonstrate, establish, confirm, corroborate | 证实、确定、验证 |
| 4 | 证明 | prove, definitively, unambiguously, conclusively | 证明、确凿、无疑 |

### 使用规则

1. **同级替换**：`suggest` ↔ `indicate`、`show` ↔ `observe`、`demonstrate` ↔ `confirm`。安全。
2. **降级需授权**：`demonstrate` → `suggest` 削弱了作者主张，属于内容修改，不由润色者决定；保留并 flag。
3. **升级禁止**：`suggest` → `demonstrate`、`may` → `is`，一律回滚。
4. **位置可动，级别不可动**：`These data suggest that X may ...` 可改为 `X may ... , as these data suggest`，级别序列不变。
5. **一句多级**：`may` + `prove` 同句属于语义冲突，标注 `HEDGE-MIX`，只改语言不改强度。

### 常见陷阱

| 原文 | 危险改写 | 原因 |
| --- | --- | --- |
| `may contribute to` | `contributes to` | 删掉推测，变成断言 |
| `is associated with` | `is caused by` | 相关升级为因果 |
| `is consistent with` | `demonstrates` | 解释关系升级为证实 |
| `partially reversed` | `reversed` | 程度被抹平 |
| `remains to be established` | `was established` | 未完成变成已完成 |

## 二、因果三级

| 级别 | 关系 | 英文 | 中文 |
| --- | --- | --- | --- |
| 强 | 直接因果 | cause, lead to, result in, induce, promote, drive, trigger | 导致、引起、造成、促使、促进 |
| 弱 | 部分贡献 | contribute to, facilitate, modulate, be involved in | 有助于、参与、调节 |
| 弱相关 | 关联 | be associated with, correlate with, be linked to, co-occur with, be accompanied by | 相关、关联、伴随 |

### 判定要点

- `X was associated with Y` 只说明共变，不说明方向；改成 `X increased Y` 即升级。
- `A because B` 是因果；`A although B`、`A while B` 不是。
- `These results suggest that X drives Y` 中的因果在从句内，情态在句外；两者都要保留。
- `contribute to` 与 `cause` 不可互换；`be involved in` 最弱，常被误升级。

## 三、统计表述

| 表述 | 含义 | 不可改为 |
| --- | --- | --- |
| `P < 0.05` | 显著性阈值 | `P = 0.05`、`P < 0.01` |
| `significant` | 统计显著 | `substantial`、`marked`（语义不同） |
| `no significant difference` | 未检出差异 | `no difference`（把统计结论变成事实结论） |
| `trend toward` | 未达显著 | `significant` |
| `n = 3` | 独立重复数 | 省略或改写 |

## 四、改写时的自检问句

1. 我改动的位置是否承载数值、引用、统计量或限定词？
2. 换掉的动词与原动词是否同一情态级别？
3. 原句是相关还是因果？改写后是否仍然如此？
4. 否定词、量词、范围短语是否都还在？
5. 如果作者看到这处改动，会不会认为主张被改强或改弱了？

任一项不确定：保留原文，写入 `flags.json`。
