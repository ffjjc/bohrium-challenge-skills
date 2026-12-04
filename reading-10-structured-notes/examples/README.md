# 示例：一次真实运行的输入与输出

本目录的文件来自对 `Attention Is All You Need`（arXiv:1706.03762）的一次完整运行，不是手工编写的示意数据。

| 文件 | 说明 |
|-|-|
| `example-draft.json` | 模型阅读 `reading_pack.md` 后写出的草稿，27 条主张、37 条锚点，覆盖 16 个章节 |
| `expected-result.json` | `contract.py` 按契约 `case_id/summary/structured_notes/evidence/status/uncertainty` 生成的交付结果 |
| `expected-notes.md` | 同一份数据的可读笔记，含结论—证据对照表 |

复现方式（把 PDF 换成本机路径）：

```bash
S=/skills/weekly-skill/scripts
python $S/extract.py --work $WORK --source /path/to/attention.pdf
python $S/layout.py  --work $WORK
python $S/outline.py --work $WORK
python $S/coverage.py --work $WORK
cp example-draft.json $WORK/draft.json
python $S/evidence.py --work $WORK      # 期望：notes=27 anchors=37 failed_anchors=0
python $S/audit.py    --work $WORK      # 期望：findings=0 blocking=0
python $S/contract.py --work $WORK --case /path/to/case.json
python $S/check.py    --work $WORK --case /path/to/case.json   # 期望：14/14 PASS
```

`example-draft.json` 中的 block 编号（`p8.b7` 等）与那次运行的 `blocks.json` 绑定；换 PDF 或改版式后需重新生成，不能直接复用。
