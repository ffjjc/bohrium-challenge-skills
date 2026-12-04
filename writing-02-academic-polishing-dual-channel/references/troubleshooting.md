# 故障排查

按"症状 → 原因 → 处理"排列。所有命令假设 `SKILL_DIR` 指向 Skill 目录。

## 脚本无法启动

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| `python3: command not found` | 镜像无 python3 | 试 `python`；仍无则改用纯文本流程：手工按 `references/conservation-rules.md` 自查，交付 `manuscript.md` 与 `result.json` |
| `ModuleNotFoundError: common` | 未在脚本目录运行 | 所有脚本内部已 `sys.path.insert`；若仍报错，用 `python3 "$SKILL_DIR/scripts/run_all.py"` |
| 权限被拒 | 工作目录只读 | 改用 `/tmp/work` 或 `/app/work` |

## ingest 阶段

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| `no manuscript payload found` | case.json 无长文本，且无 materials | 用 `--case` 指向稿件文件，或 `--material` 追加；都没有则 `status=failed` |
| 明明有 `materials/` 却读不到 | 旧版只扫描 `/input` 绝对路径 | 现已支持相对 `case.json` 的 `materials` 列表与同目录 `materials/`；确认路径相对 case.json 所在目录 |
| `changes.csv` 在 Excel 中乱码 | 文件为无 BOM UTF-8 | 用"数据→从文本/CSV"导入并选 UTF-8，不要双击打开 |
| `case.json unreadable` | 不是 JSON | 把该文件当材料传入即可，脚本会自动识别 |
| 单元数为 1 | 全文无换行 | 先在文本中按段插入空行；或接受整段作为一个单元 |
| 语言识别为 mixed | 中文稿含大量英文术语 | 阈值已放宽；仍误判时可忽略，诊断规则按语言分支，mixed 走英文分支 |
| 参考文献被切碎 | 无空行分隔 | 已按 raw 段落整体跳过；确认 `editable=false` |

## 诊断阶段

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| 缺陷数异常多 | 词表误报 | 查看 `diagnosis.json` 的 `span`；误报可忽略，`policy.py` 只看类别与数量 |
| 明显的错误没报出 | 规则覆盖不到 | 直接改，并在 `ops.rule_id` 写 `MANUAL`；不要因为没有诊断就不改 |
| 整篇都是 L0 | 稿件确实干净 | 正确行为；`edits.json` 写 `{"edits": []}` 即可 |

## 校验阶段

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| `PLACEHOLDER missing ⟦N1⟧` | 改写时漏抄占位符 | 从 `masked.json` 复制原文，把占位符逐个放回 |
| `unknown placeholder ⟦N9⟧` | 自造了占位符 | 只能用该单元 `locks` 里列出的编号 |
| `NUM new numbers` | 补写了原文没有的数字 | 删除；数字只能来自占位符 |
| `HEDGE before=[1] after=[3]` | 动词升级 | 换回同级别动词（`references/hedge-ladder.md`） |
| `CAUS` | 相关写成因果 | 恢复 `associated with`/`contribute to` |
| `SCOPE lost: in vitro` | 删掉了范围短语 | 恢复限定条件 |
| `OVER_EDIT` | 改动幅度超预算 | 缩短改动；或把整句重写改为局部替换 |
| `UNEXPLAINED` | `ops` 没覆盖改动 | 补 `ops`；每条对应一处实质改动，含 `type` 与 `reason` |
| 单元被 rollback | 硬违规或主张句中的软违规 | 换一种改法；同一改写不要重复提交 |

## 装配阶段

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| 契约字段为空 | 字段名不在映射表 | 在 `references/output-contract.md` 查别名；仍无则用规范模式并在 `uncertainties` 说明 |
| `case_id` 不一致 | 输入没有明确编号 | 取 `case.json` 的 `id`/`case_id`，或文件名；不要自造 |
| result.json 过大 | 全量 changes 内联 | 保留必要字段；`ledger.json` 可承载全量 |

## selfcheck 报错

| 症状 | 处理 |
| --- | --- |
| `missing file` | 重跑 compose/assemble；确认 write 权限 |
| `placeholder left in manuscript` | verify 未还原占位符；检查 `locks.json` 是否与本次 `edits.json` 同批生成 |
| `contract field missing` | 用规范模式补齐或在装配层补字段 |
| `kept but text changed` | 未提交修改的单元被改动；重新 compose |

## 时间与预算

- 剩余时间 < 120 秒：只改摘要与结论，先跑 compose + assemble 落盘。
- 请求数接近上限：按 `plan.json` 的 `level` 过滤，只处理 L2/L3。
- 长文：`policy.py` 已按章节设上限；必要时把 `intensity` 设为 L1 再跑一遍。

## 不要做的事

- 不要手工拼接成稿绕过 `compose.py`：会丢失偏移对应与变更表。
- 不要为了通过校验而删掉 `edits.json` 中的 `ops`。
- 不要把回滚后的原文当成"模型输出"再报告一次。
