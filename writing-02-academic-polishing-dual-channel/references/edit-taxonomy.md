# 缺陷分类与严重度

用于判断"改什么"和"改到什么程度"。`diagnose.py` 的 `rule_id` 前缀与本表一致。

## 严重度定义

| 严重度 | 含义 | 是否必须改 |
| --- | --- | --- |
| critical | 客观错误：语法、拼写、标点、不一致、情态误用 | 必须改；L1 起 |
| major | 影响可读性或学术语域：冗余、长句、口语化、术语漂移 | 应改；L2 |
| minor | 偏好性：轻微啰嗦、非正式但不影响理解 | 可改可留 |
| semantic_risk | 不是错误，是"改到这里可能改变科学含义"的位置 | 只标注，改动前后必须过语义校验 |

## 类型表

### 基础语言（critical）

| rule_id | 典型表现 | 处理 |
| --- | --- | --- |
| `SPELL-*` | `recieve`、`seperate`、`occured` | 直接改正 |
| `SVA-PLURAL` / `SVA-SINGULAR` | `The membranes was incubated`、`The expression level of HIF-1α were` | 改谓语，不改主语 |
| `MODAL-INFLECT` | `may plays`、`could existed` | 情态后改原形 |
| `TENSE-METHODS` | 方法部分 `we measure` 叙述已完成操作 | 改过去时 |
| `PUNCT-*` | 标点前空格、括号不配对、重复标点 | 修正标点 |
| `ART-A` / `ART-AN` / `ART-MISSING` | `a experiment`、句首裸单数名词 | 补/改冠词 |
| `PREP-*` | `consistent to`、`depend of`、`associated to` | 改搭配 |

### 学术表达（major）

| rule_id | 典型表现 | 处理 |
| --- | --- | --- |
| `REDUND-*` | `in order to`、`due to the fact that`、`It should be noted that` | 压缩，不删信息 |
| `NOMINAL` | `the implementation of the detection of` | 改动词 |
| `LONG-SENTENCE` | 英语 >45 词或 4 个 `and` | 拆句，保持逻辑连接 |
| `SEMICOLON-CHAIN` | 两个以上分号串联 | 改独立句 |
| `PASSIVE-CHAIN` | 40 词内 3 处被动（方法部分除外） | 部分改主动 |
| `REG-INFORMAL` | `a lot of`、`It is well known that`、`plays an important role` | 改书面、可核查表述 |
| `REG-PROMOTIONAL` | `groundbreaking`、`unprecedented`、`填补空白` | 改为具体贡献 |
| `REG-ABSOLUTE` | `proves`、`always`、`完全`、`毫无疑问` | 保留强度但提请作者确认；不擅自削弱 |
| `REG-VAGUE` | `some`、`recently`、`provide a theoretical basis` | 具体化或保留 |
| `ZH-REDUND` | `进行了……的研究`、`具有……的作用`、`众所周知` | 删空泛框架 |
| `ZH-LONG` | 中文单句 >95 字 | 按语义切分 |
| `ZH-DE` | 一句 4 个以上"的" | 改动宾结构 |
| `ZH-BEI` | 连用"被"弱化主语 | 改主动并补出实施者 |
| `ZH-COMMA` | 一句 5 个以上逗号 | 按命题切分 |

### 连贯与指代（major/minor）

| rule_id | 典型表现 | 处理 |
| --- | --- | --- |
| `REF-THIS` | 句首 `This is/was/shows` 无明确所指 | 补出名词（`This reduction ...`） |
| `TERM-VARIANT` | 全文同一概念两种写法 | 统一，写入术语表 |

### 科研语义风险（semantic_risk）

| rule_id | 触发条件 | 处理 |
| --- | --- | --- |
| `HEDGE-MIX` | 同句既有推测（`may`）又有证明（`prove`） | 不改强度，只改语言；必要时 flag |
| `CAUS-MIX` | 同句既 `associated with` 又 `caused by` | 保留原强度，不合并 |
| `STAT-NO-TEST` | 出现"显著"但同句无统计量 | 确认同段是否已有；无则保留原表述 |

## 不该改的典型情形

- 原文已经准确、简洁：`There was no significant difference in viability between the two groups under normoxia (Fig. 2d).` 保留。
- 学科固定搭配：`in vitro`、`Western blot`、`2−ΔΔCt`、`crescent-shaped` 之类的领域表达，不按通用英语改写。
- 作者的限定词选择：`partially reversed` 不能改成 `reversed`，`candidate target` 不能改成 `target`。
- 已锁定的数字与引用所在短语：可以调动语序，不能改变量值或归属。
