# SciTrans-Pro 版本说明

## 2.1.0（本包）

本包提供的是 **Skill 本体**（`SKILL.md` + `sci_trans.py` + 词表数据 + 最小示例），不是任何固定案例的
预先翻译结果。评测时由评测器把本目录安装为 `/skills/weekly-skill`，再由 Agent 在 `/input/case.json`
指向的真实材料上现场执行。

组成：

| 文件 | 作用 |
|-|-|
| `SKILL.md` | 调用契约：五步流程、批次模板、修订协议、质量门与已知限制 |
| `sci_trans.py` | 确定性工具：解析分段、术语索引、字面量保护、V0–V8 校验、装配与自评 |
| `data/cues.json` | 关系线索词表（否定/条件/比较/让步/因果/模糊限定） |
| `data/terms_seed.json` | 通用学术术语种子表（89 条，作为建议而非强制） |
| `examples/` | 三句样例的输入与**示意输出**（非评测结果） |

本轮相对上一版的改动：docx/tex 输入、缩写作为 keep_en 术语、复合单位绑定、化学式软校验、
`V8` 句级完整性、`--unit para` 段落单元、`translation.md` 与 `scorecard`。

运行环境：Python 3.8+；PDF 需要 `pdftotext` 或 `pypdf`；其余为标准库。无网络调用。

提交通道：自建 bundle，入口 src/reproduce.py 为可执行脚本，Dockerfile 为可构建镜像。
