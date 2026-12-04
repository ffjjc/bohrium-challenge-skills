# 质量门：lint 码与 quality_index

本文件是 `run.py lint` / `run.py score` 的判据说明。代码在 `scripts/nanoev/quality.py`，与 `docs/rules.md` §11 的选句规则互补：选句规则决定"抽哪句"，本文件决定"这条断言能不能发布"。

## 1. 交付门槛

| 指标 | 门槛 | 说明 |
|---|---|---|
| `quality_index` | ≥ 85 | 加权分，见第 3 节 |
| `not_atomic` 计数 | 0 | 原子性是硬门，不是扣分项 |
| `not_substring` 计数 | 0 | 断言必须是证据片段的连续子串 |
| `verification.summary.checks_error` | 0 | 九层校验不得有 error |
| 断言数 | 8–14 / 案例 | 少于 8 条通常覆盖不足；多于 14 条多为方法流水账 |

`lint` 通过时退出码 0，否则 2；`work/lint.json` 保存逐条缺陷，`out/scorecard.json` 保存聚合结果。

## 2. lint 码

| code | 触发条件 | 修法 | 例子 |
|---|---|---|---|
| `too_long` | 断言 > 26 词 | 在第二个发现处拆句 | `A retained 83.2% … and the pristine retained 61.4% …` → 两条 |
| `multi_clause` | 出现 `;`、`whereas`、`while`、`, and` | 保留首个分句，其余移入 qualifiers 或另立一条 | `X increased, and Y decreased` |
| `not_atomic` | `atomize.analyse_claim` 判定非原子（多量值、多主体、多客体、条件入客体、比较缺对照、协调从句） | 按打印的 `suggestion` 拆或补 | 同句两个 `%` 数值 |
| `not_substring` | 断言（去句末标点、空白折叠）不是引文的子串 | 改回原文措辞，或换证据 | 把 `retained` 改写成 `maintains` |
| `pronoun_subject` | 断言以 There/Their/These/It 等起头 | 写出实体名 | `Their build heights were …` |
| `value_missing` | 断言含数字而 `object.value` 为空 | 从引文照抄数字 | `increased to 21.3%` |
| `value_not_in_quote` | `object.value` 的字面形式不在引文中 | 改数字或置 null | 引文 `83.2%`，断言写 `83%` |
| `missing_qualifier` | 断言含温度/倍率/循环/时间/浓度/压力，而 qualifiers 无对应键 | 补该键，值取自原文 | `at 1C` → `current_rate` |
| `causal_overreach` | 断言出现 proves/causes/because 等，而引文没有 | 改 `associated_with`，或换机制句 | `X causes Y` 而原文只给相关 |
| `overbroad` | 断言加了 all/always/never/any/every，引文没有 | 恢复原文范围，或补 `population`/`site` | `all samples` → `the 12 tested samples` |
| `missing_page` | 证据无 `locator.page` | 从 `work/candidates.md` 抄页码 | — |
| `duplicate` | 与另一条断言同文 | 删一条，或保留证据更强的那条 | 摘要与结论重复句 |

## 3. quality_index

| 分项 | 权重 | 计算 |
|---|---|---|
| `atomicity` | 0.25 | 通过原子性判定的比例 |
| `evidence_coverage` | 0.20 | 有 `quote` 的比例 |
| `locator_coverage` | 0.15 | 有 `locator.page` 的比例 |
| `value_rate` | 0.15 | `object.value` 非空的比例 |
| `condition_rate` | 0.10 | `qualifiers` 非空的比例 |
| `clean_rate` | 0.15 | 无任何 lint 缺陷的比例 |
| 元数据（加分项） | 0.10 | `title/authors/year/doi` 齐备比例，按 `0.9×主分 + 0.1×元数据` 折算 |

`value_rate` 只统计"原文确有数量"的断言；纯定性断言不计入分母惩罚，但会被 `qualitative_cap` 限制在总量的 1/3 以内，避免整篇都是"X 很重要"。

## 4. 与其他层的关系

- `atomize.py`：结构判据（是否可独立判断真假），lint 直接调用，不重复实现。
- `bind.py`：证据支持向量 ≥ 0.8；lint 的 `not_substring`/`value_not_in_quote` 是其补充——支持向量看词覆盖，lint 看字面一致性。
- `verify.py` 九层：发布后的结构校验（四图、SHACL、重定位、重算标识），与 lint 的写作期校验分工明确。

## 5. 一次修订的典型顺序

1. `lint` → 先修 `not_atomic` 与 `not_substring`（结构错），再看 `value_*`（数值错）。
2. `compile` → 逐条处理 `needs_split` / `insufficient` / `unresolved`。
3. `verify` → 只看 `FAIL` 行。
4. `score` → `quality_index` 与 `issues_by_code` 存档，供对照实验比较。

