# 版本与评分对应关系

本仓库的目录分两类：**已出分的主版本**（发布的是实际提交并被评测的那一份）与**待出分的新版本**（已提交、仍在平台队列）。下表按题目列出全部已知 attempt，数据取自比赛平台 `playground attempt list` / `status` 返回。

| 题目 | 目录 | 平台 attempt | 状态 | 平台评分 |
|---|---|---|---|---|
| 阅读01 | reading-01-document-parsing | 121031 | scored | 0 |
| 阅读01 | reading-01-document-parsing | 127254 | scored | 0 |
| 阅读01 | reading-01-document-parsing | **130279** | scored | **56.6667** |
| 阅读01 | reading-01-document-parsing | 134048 | pending_review | — |
| 阅读01 | reading-01-document-parsing | 138174 | pending_review | — |
| 阅读01 | reading-01-document-parsing | 140307 | scored | 54 |
| 阅读01 | reading-01-document-parsing | 142211 | submitted | 待出分 |
| 阅读01 | reading-01-document-parsing | 142930 | submitted | 待出分（38 文件完整版） |
| 阅读01 | reading-01-document-parsing-v2 | 142979 | submitted | 待出分（证据闭合变体） |
| 阅读03 | reading-03-literature-translation | 127293 / 131890 / 138179 | evaluation_error | — |
| 阅读03 | reading-03-literature-translation | 141795 | submitted | 待出分 |
| 阅读10 | reading-10-structured-notes | 127299 | scored | 0 |
| 阅读10 | reading-10-structured-notes | 131891 | pending_review | — |
| 阅读10 | reading-10-structured-notes | **134087** | scored | **75** |
| 阅读10 | reading-10-structured-notes | 140292 | scored | 70.3333 |
| 阅读10 | reading-10-structured-notes | 142206 | submitted | 待出分 |
| 阅读10 | reading-10-structured-notes-v3-evidence | 142875 | submitted | 待出分 |
| 阅读10 | reading-10-structured-notes-v4-kb | 142877 | submitted | 待出分 |
| 阅读14 | reading-14-nanopublications | 127301 | scored | 0 |
| 阅读14 | reading-14-nanopublications | **131893** | scored | **66**（提交包未留存，未发布） |
| 阅读14 | reading-14-nanopublications | 134085 | pending_review | — |
| 阅读14 | reading-14-nanopublications | **138180** | scored | **63** |
| 阅读14 | reading-14-nanopublications | 140302 | scored | 54.6667 |
| 阅读14 | reading-14-nanopublications | 142207 | submitted | 待出分 |
| 阅读14 | reading-14-nanopublications-claimnet | 142808 | submitted | 待出分 |
| 阅读14 | reading-14-nanopublications-decompose | 142811 | submitted | 待出分 |
| 阅读15 | reading-15-knowledge-graph | **134091** | scored | **64.3333** |
| 阅读15 | reading-15-knowledge-graph | 140313 | evaluation_error | — |
| 阅读15 | reading-15-knowledge-graph | 141744 / 141749 | submitted | 待出分 |
| 阅读15 | reading-15-knowledge-graph | 142205 | submitted | 待出分 |
| 阅读15 | reading-15-knowledge-graph-verified | 142964 | submitted | 待出分 |
| 阅读15 | reading-15-knowledge-graph-celgraph | 142970 | submitted | 待出分 |
| 写作02 | writing-02-academic-polishing | 134183 | scored | 68.6667 |
| 写作02 | writing-02-academic-polishing | **140306** | scored | **75** |
| 写作02 | writing-02-academic-polishing | 140311 | scored | 73.6667 |
| 写作02 | writing-02-academic-polishing | 142208 | submitted | 待出分 |
| 写作02 | writing-02-academic-polishing-dual-channel | 142473 或 142515 | submitted | 待出分（对应关系待确认） |
| 写作02 | writing-02-academic-polishing-rule-first | 142515 或 142473 | submitted | 待出分（对应关系待确认） |

加粗为该题目前的最好成绩。`submitted` 表示已受理但尚未给出分数；`pending_review` 表示评测异常后转人工；`evaluation_error` 表示评测器报错，未产生有效分数。

## 映射的确定程度

- 阅读10、阅读14 的新变体与 attempt 按提交时间先后一一对应（142875 早于 142877；142808 早于 142811），与仓库文件上传时间一致。
- 写作02 的两个新变体提交时间仅相隔 5 分钟，平台侧无法区分，故标注为「二者之一」，不做断言。

## 两点取舍

1. **阅读01**：历史最高分 56.6667 属于早期三文件实现（`parse.py`）。仓库现在发布的是两个新版：38 文件完整版（attempt 142930）与在其上增加证据闭合层的 v2（attempt 142979），两者均待出分；完整版此前的一次提交（140307）得分 54。分数与文件数并不单调，此处按「发布当前维护的版本」处理，不保留已废弃的三文件实现。
2. **阅读14**：最高分 66（131893）的提交包在本机未留存，因此主目录发布的是有完整包的 63 分版本（138180），不冒充 66 分那一次。

## 未收录的题目

写作04 参考文献管理、写作08 引言写作、写作09 方法与实验、写作13 LaTeX 四题，题面未设 GitHub 公开作品附加分条款，故不在本仓库内。

## 数据来源

- 分数与状态：比赛平台 `playground attempt list` / `playground status` 返回，本地副本位于各题工作目录的 `records/`。
- 目录与文件清单：本仓库 `main` 分支的实际内容。
