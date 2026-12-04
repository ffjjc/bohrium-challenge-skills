# 抽取规则（rules.md）

本文件回答"抽什么、怎么拆、怎么判断能不能抽"，供模型在有限预算内做一致决策。脚本能机械检查的部分以脚本为准；本文件只写脚本无法判断的科学语义。

## 1. 什么算一条可发表的科学断言

满足全部四条才抽：

1. **可判真假**：读者能凭原文与领域常识判断它对不对，而不是一句提问、愿望或背景铺陈。
2. **有归属**：能确定是本文作者的结果，还是作者引用的他人结果。引用的他人结果只在本题明确要求综述型知识单元时才抽，且 `claim_type` 记为 `background`、`assessment` 记为 `direct` 但证据 `role` 为 `contrast`。
3. **有位置**：能在原文中找到支撑它的连续片段。
4. **有信息量**：给出方向、量值、机制、条件或反例之一；"性能优异""具有重要意义"这类评价不抽。

不抽：摘要里的研究背景、方法罗列（除非断言本身关于方法性能）、致谢、作者贡献、文献列表、图注里的纯标注。

## 2. 优先抽取的顺序

1. 结果节的定量结论（含数值、单位、对照、条件）；
2. 摘要中与结果节一致的定量结论（不一致时以结果节为准并把差异写入 `uncertainty`）；
3. 结论节的方向性结论（不带数值也可以，但必须有条件）；
4. 方法节中关于方法性能或条件的可检验陈述；
5. 负面结果与局限（`claim_type` = `negative_result` / `limitation`）；
6. 机制解释（`claim_type` = `mechanism`，`assessment` 多为 `inferred`）。

数量不是目标。一个案例 8–15 条高质量断言优于 30 条含混断言；若原文只有一个结果，就只抽一条。

## 3. 原子化判据（脚本会检查其中六类）

一条断言 = 一个主语 + 一个谓词 + 一个宾语 + 一组限定条件。

必须拆开的情形：

- 主语或宾语是并列实体（"A and B 均提高…"）；
- 两个从句由 while / whereas / but / however / 而 / 但 连接，各自可独立判断；
- 一句话里两个量值各自可真可假（"容量 160 mAh g-1，保持率 83%"是两条：量值与保持率）；
- 比较句缺对照方（"显著更高"必须补出"比什么高"）。

不必拆开的情形：

- 数值与其单位、误差、置信区间同属一个量值；
- 主语带定语（"再生后的 LiFePO4 正极"是一个实体）；
- 条件短语（"在 1C 下"）属于限定条件，不是第二个命题。

## 4. 限定条件的守恒

抽一条断言时，逐项问原文是否给了下列信息，给了就必须进 `qualifiers`：

样本/材料（`sample`）、温度（`temperature`）、时间或循环数（`time`/`cycles`）、倍率或电流（`current_rate`）、电压窗口（`voltage`）、电解液/溶剂（`electrolyte`/`solvent`）、方法（`method`）、对照（`comparator`）、统计（`statistics`）。

判断标准：如果去掉某个条件后断言的适用范围明显变大，该条件就是必需的。例如"500 次循环后保持 83%"去掉循环数就变成永久成立，属于丢失关键限定。

原文确实没给的，不补、不猜；在结果中登记为证据缺口。

## 5. 情态与否定

| 原文表述 | polarity | modality | assessment |
|---|---|---|---|
| "X increased Y by 12%" | positive | asserted | direct |
| "X did not change Y" | negative | asserted | direct |
| "X may stabilize Y" | positive | possibility | direct（原文确实这样表述） |
| "These results suggest X stabilizes Y" | positive | hypothesis | inferred |
| "We propose that X works by …" | positive | hypothesis | inferred |
| "No significant difference was found" | negative | asserted | direct，并在 `qualifiers.statistics` 记录检验 |

"未达显著"只能写成统计结论，不能写成"无效果"。相关性不得改写为因果：原文用 associated with/correlated，谓词只能是 `associated_with`。

## 6. 证据选择

- 优先取包含"主语词 + 谓词线索 + 宾语词 + 量值 + 条件"的最短连续片段；脚本会自动收缩，模型给整句即可。
- 表格给出数值、正文给出结论时，证据取表格行加上图注或表注；两条证据分别标 `measurement` 与 `caption`。
- 图注给出条件时，条件证据标 `condition`。
- 引文必须来自 `candidates.md` 或原文，不得改写、不得拼接两处不相邻的句子。跨段支持用两条证据，不用省略号拼接。

## 7. 归属判断

- 段落中出现 `et al.`、`[12]`、`(2021)` 且句子是"X reported that…"：他人结果，不是本文结论。
- 本文结论通常伴随 "we show / here we report / our results" 或位于 Results 节且无引用标记。
- 无法判断归属时，`claim_type` 记 `observation`，并在 `audit.json` 触发 `attribution_risk`，由校验器提示。

## 8. 重复与冲突

- 同一结论在摘要与结果节各出现一次：只保留一条，证据取结果节，摘要作为第二条证据（role=`contrast` 不合适时用 `measurement`）。
- 数值不同：先核对条件（循环数、倍率、温度）；条件相同才是冲突，标 `assessment=conflict` 并扣留；条件不同是不同断言，分别保留并在 `REPORT.md` 成组展示。
- 单位不同（mA h g-1 与 mAh/g）：视为同一单位，规范化后比较。

## 9. 预算纪律

- 一次只处理 `candidates.md` 给出的候选句；不要要求读全文。
- 每条断言最多一次补证请求；补不到就扣留，不反复尝试。
- 不确定的宁可不抽：扣留会被记录为诚实项，编造会污染全部下游校验。

## 10. 禁止事项

- 不得虚构 DOI、作者、年份、页码、表征手段或统计量。
- 不得把不同材料、不同温度、不同模型版本的结果合并成一条断言。
- 不得用外部知识补充原文没有的机制。
- 不得为了让断言"看起来更完整"而添加原文没有的限定条件。
