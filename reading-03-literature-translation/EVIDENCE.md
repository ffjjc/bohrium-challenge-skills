# 实测证据（可复算）

本文件只记录本包内工具在本机跑出来的数字，命令与输入都在包里或仓库记录中，可重跑复核。
它不是译文质量的证明——检查器只能判断"已知错误类型是否被抓住"，不能判断文风是否地道。

## 1 检查灵敏度（注入实验）

输入：`cleanroom-bio-001`，12 段生物医学摘要，译文由独立 agent 在不看本工具的情况下产出
（`records/repair-v2/cleanroom/`）；随后逐条注入已知缺陷，再跑 `check`。

| 注入的缺陷 | 触发的规则 | 是否检出 |
|-|-|-|
| 化学式数字被改（HER2→HER9） | `V2_chem_missing`（soft） | 是 |
| 否定被删除 | `V5_polarity_missing`（hard） | 是 |
| 模糊限定被硬化（可能→证明） | `V5_cue_missing_hedge`（soft） | 是 |
| 整段未译，原文照抄 | `V6_untranslated` + `V7_ratio` | 是 |
| 少一行译文 | `V1_missing`（hard） | 是 |
| 已锁定术语被换名 | `V4_term`（hard） | 是 |

6 条注入全部被标记；同一份**未注入**的译文跑 `check`：hard 0、soft 0，无误报。
局限：单案例、12 段、注入类型由我们选定，不能外推为"任意错误都能抓住"。

## 2 回归测试

`tests/test_sci_trans.py` 39 项，覆盖分段、保护、校验、装配、契约映射、段落单元与单位绑定，
在 `SCI_TRANS_MODULE=<本包>/sci_trans.py` 下全部通过（`Ran 39 tests … OK`）。

## 3 端到端

- `examples/` 三句样例：`prepare → check → assemble` 产出 `result.json`，`status: success`；
- 12 段 cleanroom 案例：`status: success`，`coverage.missing = 0`，`checks.hard = 0`；
- 自检：`python3 sci_trans.py selftest` 覆盖 8 项，无网络、无模型调用。

## 4 本轮修复（由实验暴露）

`V4_term` 原先跳过只出现一次的术语（"与自身不一致"不成立），导致单次出现的锁定译名被换名时
没有提示。现改为照样检查、按 advisory（soft）上报，注入实验中该条由"未检出"变为"检出"。

## 5 未覆盖

- 未做人工译后编辑的盲评对比，因此不声称"比人工更准"；
- 未在 GPU 环境测过超长论文（>300 段）的分批耗时；
- 双栏版式与公式的阅读顺序依赖上游提取器，本包只做校验与提示。
