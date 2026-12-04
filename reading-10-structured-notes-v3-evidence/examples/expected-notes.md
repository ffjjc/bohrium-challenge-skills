# Attention Is All You Need

authors: Ashish Vaswani, Noam Shazeer, Niki Parmar, Jakob Uszkoreit, Llion Jones, Aidan N. Gomez, Lukasz Kaiser, Illia Polosukhin · year: 2017 · venue: NeurIPS 2017 (arXiv:1706.03762)

- status: success
- case_id: dev-p1-attention

## 与本问题的相关性
- 问题：该模型如何降低序列建模中的顺序计算量？
  - 回应：以自注意力取代循环层：自注意力用常数级顺序操作连接所有位置，循环层需要 O(n) 顺序操作；多头注意力在降低每个头维度的同时保持总计算量与全维单头注意力相当，因此可以在不增加计算的前提下并行化。
  - 证据 [p6.b13 · p6]：As noted in Table 1, a self-attention layer connects all positions with a constant number of sequentially executed operations, whereas a recurrent layer requires O(n) sequential operations.
  - 证据 [p5.b5 · p5]：Due to the reduced dimension of each head, the total computational cost is similar to that of single-head attention with full dimensionality.

## 结构化笔记
### 研究问题
能否完全去掉循环与卷积、仅用注意力机制完成序列转换，并在翻译质量与训练并行度上同时优于循环/卷积模型？

### 数据
WMT 2014 English-German（约 4.5 million 句对）、WMT 2014 English-French（36M 句）、WSJ 部分 Penn Treebank（约 40K 句，半监督设置另用约 17M 句外部语料）

### 方法与参数
编码器—解码器各 6 层；多头自注意力 h = 8、dk = dv = 64；dmodel = 512、dff = 2048；正弦位置编码；前馈网络逐位置两层线性变换加 ReLU；Adam（β1 = 0.9、β2 = 0.98、ε = 10-9）配 warmup 4000 的学习率调度；dropout 0.1、label smoothing 0.1

### 评价指标
BLEU（翻译质量）、训练 FLOPs 与训练时间（成本）、dev perplexity、成分句法分析 F1

### 实验与结果
- metric: BLEU (EN-DE)；value: 28.4；condition: WMT 2014，big 模型；evidence: p8.b7
- metric: BLEU (EN-FR)；value: 41.0；condition: WMT 2014，big 模型；evidence: p8.b8
- metric: BLEU 差 (single-head 对最佳设置)；value: 0.9；condition: Table 3 row (A)；evidence: p9.b5
- metric: F1 (WSJ only)；value: 优于 Berkeley Parser；condition: 仅 WSJ 40K 句；evidence: p10.b5

### 前提与假设
- 解释点积方差时假设 q、k 各分量独立、均值 0、方差 1（3.2.1）
- 残差连接要求子层与嵌入层输出维度一致，故 dmodel = 512

### 结论
Transformer 是首个完全基于注意力的序列转换模型，在两个 WMT 2014 翻译任务上刷新单模型最好成绩，并以更少的训练时间达到该结果

### 贡献
- 提出仅用注意力（无循环、无卷积）的序列转换架构
- 多头注意力与缩放点积注意力
- 正弦位置编码
- 在机器翻译与成分句法分析上验证架构的通用性

### 局限
- 论文未报告多次运行的方差或显著性检验（agent_inference：原文无对应段落）
- 正弦编码可外推到更长序列只是作者给出的理由，未提供外推实验（author_interpretation）
- 成分句法分析的半监督设置依赖约 17M 句外部语料（reported），与架构本身的贡献需分开看待

### 可复现性
数据规模与训练细节在 5.1–5.4 给出（4.5 million 句对、37000 BPE 词表、25000 tokens/batch、8×P100、100,000 与 300,000 steps、Adam 参数、warmup 4000、dropout 0.1、label smoothing 0.1）；未给出代码链接与随机种子，未见多次运行结果

## 结论—证据对照

| 主张 | 状态 | 页码 | 原文 |
|-|-|-|-|
| 提出完全基于注意力机制的 Transformer，去掉循环与卷积 | reported | p1 | We propose a new simple network architecture, the Transformer, based solely on attention mechanisms, dispensing with recurrence and convolutions entirely. |
| 在 WMT 2014 English-German 上取得 28.4 BLEU，比已有最好结果（含 ensemble）高出 2 BLEU 以上 | reported | p1 | Our model achieves 28.4 BLEU on the WMT 2014 English-to-German translation task, improving over the existing best results, including ensembles, by over 2 BLEU. |
| English-French 上以单模型取得 41.8 BLEU，训练 3.5 days，训练成本远低于此前最好模型 | reported | p1 | On the WMT 2014 English-to-French translation task, our model establishes a new single-model state-of-the-art BLEU score of 41.8 after training for 3.5 days on  |
| 作者主张该架构显著提升并行度，训练时间远少于此前模型即可达到当时最好的翻译质量 | reported | p2 | The Transformer allows for significantly more parallelization and can reach a new state of the art in translation quality after being trained for as little as t |
| 卷积类模型关联任意两个位置的运算数随距离增长：ConvS2S 线性、ByteNet 对数 | reported | p2 | In these models, the number of operations required to relate signals from two arbitrary input or output positions grows in the distance between positions, linea |
| 沿用编码器—解码器结构：编码器把符号序列映射为连续表示，解码器按其自回归方式逐元素生成输出 | reported | p2 | Most competitive neural sequence transduction models have an encoder-decoder structure [5, 2, 35]. Here, the encoder maps an input sequence of symbol representa |
| 编码器由 N = 6 个相同层堆叠，每层含两个子层；为使残差连接成立，所有子层与嵌入层输出维度统一为 512 | reported | p3 | Encoder: The encoder is composed of a stack of N = 6 identical layers. Each layer has two sub-layers. |
| 编码器由 N = 6 个相同层堆叠，每层含两个子层；为使残差连接成立，所有子层与嵌入层输出维度统一为 512 | reported | p3 | To facilitate these residual connections, all sub-layers in the model, as well as the embedding layers, produce outputs of dimension dmodel = 512. |
| 缩放点积注意力对 query 与所有 key 求点积、除以维度的平方根后过 softmax 得权重；作者怀疑维度较大时点积过大会把 softmax 推入梯度极小的区域，因此做缩放 | reported | p4 | We compute the dot products of the query with all keys, divide each by dk , and apply a softmax function to obtain the weights on the values. |
| 缩放点积注意力对 query 与所有 key 求点积、除以维度的平方根后过 softmax 得权重；作者怀疑维度较大时点积过大会把 softmax 推入梯度极小的区域，因此做缩放 | reported | p4 | We suspect that for large values of dk , the dot products grow large in magnitude, pushing the softmax function into regions where it has extremely small gradie |
| 多头注意力使用 h = 8 个头，每头维度 dk = dv = 64；由于每头维度降低，总计算开销与全维单头注意力相当 | reported | p5 | In this work we employ h = 8 parallel attention layers, or heads. For each of these we use dk = dv = dmodel /h = 64. |
| 多头注意力使用 h = 8 个头，每头维度 dk = dv = 64；由于每头维度降低，总计算开销与全维单头注意力相当 | reported | p5 | Due to the reduced dimension of each head, the total computational cost is similar to that of single-head attention with full dimensionality. |
| 文中指出多头注意力在模型里有三处不同用法（原文随后逐条列出） | reported | p5 | The Transformer uses multi-head attention in three different ways: |
| 每个编码器/解码器层还含逐位置的前馈网络：两层线性变换夹一个 ReLU，输入输出维度 512、内层维度 2048 | reported | p5 | In addition to attention sub-layers, each of the layers in our encoder and decoder contains a fully connected feed-forward network, which is applied to each pos |
| 每个编码器/解码器层还含逐位置的前馈网络：两层线性变换夹一个 ReLU，输入输出维度 512、内层维度 2048 | reported | p5 | The dimensionality of input and output is dmodel = 512, and the inner-layer has dimensionality df f = 2048. |
| 用学习式嵌入把输入与输出 token 映射为 dmodel 维向量，解码器输出再经线性变换与 softmax 得到下一 token 的概率 | reported | p5 | Similarly to other sequence transduction models, we use learned embeddings to convert the input tokens and output tokens to vectors of dimension dmodel . We als |
| 作者选择正弦位置编码的理由是它可能允许模型外推到训练时未见过的更长序列 | author_interpretation | p6 | We chose the sinusoidal version because it may allow the model to extrapolate to sequence lengths longer than the ones encountered during training. |
| WMT 2014 English-German 约 4.5 million 句对，byte-pair 编码词表约 37000 tokens，每批约 25000 source tok | reported | p7 | We trained on the standard WMT 2014 English-German dataset consisting of about 4.5 million sentence pairs. |
| WMT 2014 English-German 约 4.5 million 句对，byte-pair 编码词表约 37000 tokens，每批约 25000 source tok | reported | p7 | Sentences were encoded using byte-pair encoding [3], which has a shared sourcetarget vocabulary of about 37000 tokens. |
| WMT 2014 English-German 约 4.5 million 句对，byte-pair 编码词表约 37000 tokens，每批约 25000 source tok | reported | p7 | Each training batch contained a set of sentence pairs containing approximately 25000 source tokens and 25000 target tokens. |
| 训练在单机 8 块 NVIDIA P100 上进行；base 模型训练 100,000 steps（12 hours），big 模型 300,000 steps（3.5 days） | reported | p7 | We trained our models on one machine with 8 NVIDIA P100 GPUs. |
| 训练在单机 8 块 NVIDIA P100 上进行；base 模型训练 100,000 steps（12 hours），big 模型 300,000 steps（3.5 days） | reported | p7 | We trained the base models for a total of 100,000 steps or 12 hours. |
| 训练在单机 8 块 NVIDIA P100 上进行；base 模型训练 100,000 steps（12 hours），big 模型 300,000 steps（3.5 days） | reported | p7 | The big models were trained for 300,000 steps (3.5 days). |
| 优化器为 Adam，β1 = 0.9、β2 = 0.98、ε = 10-9 | reported | p7 | We used the Adam optimizer [20] with β1 = 0.9, β2 = 0.98 and ϵ = 10-9 . |
| 采用 0.1 的 label smoothing；作者报告它降低 perplexity 但提升 accuracy 与 BLEU | reported | p8 | Label Smoothing During training, we employed label smoothing of value ϵls = 0.1 [36]. This hurts perplexity, as the model learns to be more unsure, but improves |
| big 模型在 English-German 上取得 28.4 BLEU，比此前报告的最好模型（含 ensemble）高 2.0 BLEU 以上；训练 3.5 days、8 块 P | reported | p8 | On the WMT 2014 English-to-German translation task, the big transformer model (Transformer (big) in Table 2) outperforms the best previously reported models (in |
| big 模型在 English-German 上取得 28.4 BLEU，比此前报告的最好模型（含 ensemble）高 2.0 BLEU 以上；训练 3.5 days、8 块 P | reported | p8 | Training took 3.5 days on 8 P100 GPUs. |
| English-French 上 big 模型取得 41.0 BLEU，训练成本不足此前 state-of-the-art 模型的四分之一 | reported | p8 | On the WMT 2014 English-to-French translation task, our big model achieves a BLEU score of 41.0, outperforming all of the previously published single models, at |
| 单头注意力比最佳设置差 0.9 BLEU，注意力头过多同样使质量下降 | reported | p9 | While single-head attention is 0.9 BLEU worse than the best setting, quality also drops off with too many heads. |
| 用学习式位置嵌入替换正弦编码后，结果与 base 模型几乎一致 | reported | p9 | In row (E) we replace our sinusoidal positional encoding with learned positional embeddings [9], and observe nearly identical results to the base model. |
| 成分句法分析使用 4 层、dmodel = 1024 的模型，WSJ 训练集约 40K 句；半监督设置另用约 17M 句外部语料 | reported | p9 | We trained a 4-layer transformer with dmodel = 1024 on the Wall Street Journal (WSJ) portion of the Penn Treebank [25], about 40K training sentences. |
| 成分句法分析使用 4 层、dmodel = 1024 的模型，WSJ 训练集约 40K 句；半监督设置另用约 17M 句外部语料 | reported | p9 | We also trained it in a semi-supervised setting, using the larger high-confidence and BerkleyParser corpora from with approximately 17M sentences [37]. |
| 仅用 WSJ 40K 句训练时，Transformer 仍优于 Berkeley Parser | reported | p10 | In contrast to RNN sequence-to-sequence models [37], the Transformer outperforms the Berkeley-Parser [29] even when training only on the WSJ training set of 40K |
| 自注意力层以常数级顺序操作连接所有位置，循环层则需 O(n) 顺序操作 | reported | p6 | As noted in Table 1, a self-attention layer connects all positions with a constant number of sequentially executed operations, whereas a recurrent layer require |
| 结论：提出首个完全基于注意力的序列转换模型，用多头自注意力替代最常用的循环层 | reported | p10 | In this work, we presented the Transformer, the first sequence transduction model based entirely on attention, replacing the recurrent layers most commonly used |
| 结论：翻译任务上该架构的训练速度显著快于基于循环或卷积的结构 | reported | p10 | For translation tasks, the Transformer can be trained significantly faster than architectures based on recurrent or convolutional layers. |
| 结论：在两个 WMT 2014 翻译任务上都取得了新的 state of the art | reported | p10 | On both WMT 2014 English-to-German and WMT 2014 English-to-French translation tasks, we achieve a new state of the art. |

## 不确定与未报告项
- 年份与会议信息来自 arXiv 编号 1706.03762，PDF 正文与首页未标注年份/会议
- Table 2/3/4 的数值以文本流形式抽取，行列对应关系未逐格核对；本笔记只引用正文句子中的数值
- 原文中的 'sourcetarget' 是 PDF 断词合并产物（原文为 source-target），引用时保留原样

