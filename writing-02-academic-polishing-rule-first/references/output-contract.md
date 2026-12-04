# 输出契约与装配

## 一、探测顺序

`ingest.py` 依序读取：`case.json` 的 `output_contract` → `outputContract` → `contract` → `outputs`。命中即 `contract_mode=given`，否则为 `canonical`。

## 二、契约形态与装配

| 契约形态 | 例子 | 装配方式 |
| --- | --- | --- |
| 对象 | `{"case_id": "", "result": {...}, "evidence": []}` | 按字段名映射；嵌套对象递归；未知字段保留空值 |
| 数组 | `["case_id", "polished_text", "changes"]` | 输出同长度的对象数组，字段按名映射 |
| 字符串 | `"Return JSON with case_id and polished_text"` | 仅替换 `{case_id}`/`{text}` 占位符；建议以规范模式交付并在 `uncertainties` 说明 |
| 缺失 | — | 规范模式 |

字段名映射表（大小写不敏感）：

| 语义 | 可识别的键 |
| --- | --- |
| 成稿 | `polished_text`、`manuscript`、`text`、`final_text`、`revised_text`、`content` |
| 修改记录 | `changes`、`edits`、`revision_log`、`change_log`、`modifications` |
| 术语 | `glossary`、`terminology`、`terms` |
| 校验 | `verification`、`fidelity`、`checks` |
| 证据 | `evidence`、`sources`、`traceability` |
| 状态 | `status`、`state` |
| 不确定项 | `uncertainties`、`uncertainty`、`issues`、`open_questions` |

## 三、规范模式

```json
{
  "case_id": "F01",
  "result": {
    "polished_text": "……",
    "changes": [{"unit_id": "...", "level": "L2", "status": "pass", "before": "...", "after": "...",
                 "change_types": "register;grammar", "reason": "...", "risk": "medium",
                 "verified": "pass", "checks": "NUM;CIT;HEDGE"}],
    "glossary": [{"source": "...", "target": "..."}],
    "verification": {"units": 38, "edited": 10, "hard_violations": 0, "rollbacks": 0},
    "status": "complete"
  },
  "evidence": [{"unit_id": "...", "section": "...", "position": {"paragraph": 1, "sentence": 4},
                "checks": "NUM;CIT", "status": "pass"}],
  "status": "complete",
  "uncertainties": [{"kind": "rollback", "unit_id": "...", "detail": "...", "option": "..."}],
  "run": {"skill_version": "1.0.0"}
}
```

## 四、status 语义

| 值 | 条件 |
| --- | --- |
| `complete` | 全部单元已处理；没有未解决的硬违规；契约字段齐全 |
| `partial` | 有回滚超过阈值、编码损坏、长文降级、契约字段无法确定，或输入材料缺失 |
| `failed` | 找不到正文，或成稿为空 |

`partial` 不是失败：它表示结果可用但有明确边界，边界写在 `uncertainties`。

## 五、uncertainties 的 kind

| kind | 含义 |
| --- | --- |
| `input` | 输入缺失、路径异常、只读上下文说明 |
| `rollback` | 某单元因语义校验失败已回滚为原文 |
| `review` | 通过但存在软告警（如改动幅度偏大） |
| `author_confirmation` | 主张强度、术语选择等需作者决定（来自 `flags.json`） |
| `none` | 无未决项 |

## 六、常被忽略的字段

- `evidence` 不等于 `changes`：前者回答"凭什么说没改坏"（检查项与被核对片段），后者回答"改了什么"。
- `case_id` 必须来自输入，不得自造。
- `result.status` 与外层 `status` 保持一致；若契约只有一层，则保留外层。
- 部分完成的产物要先写盘再优化：`manuscript.md` 与 `result.json` 至少各有一份真实内容。
