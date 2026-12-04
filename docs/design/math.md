# CIVET 数学核查笔记

> PAPER-001 的历史数学核查与后续追加推导。§19–21 中的实现状态和待办属于当时的快照；最终功能范围见 [Final Report §§4–5](../../report/submission/CIVET_report_final.pdf)。Block、Envelope、静态 USI 和 exact Top-K 已实现；运行认证未完成，生产剪枝关闭。

本文件是 PAPER-001 的阅读和手算记录。它服从 `docs/development/CIVET_PROJECT_SPEC.md`，不构成第二份规范。实现任务仍以规范中的公式、接口和任务卡为准。

证据标签：[P] 本次从本地论文读到；[V] 本次从外部资源读到；[D] 规范已有设计决定；[H] 待实验的假设；[U] 未能核实。期刊页码按 PDF 页脚。PDF 第 1 页对应期刊第 2123 页。

手算由 2026-11-26 的一次临时解释器会话完成。该会话没有写入 `distance.py`、`upaa.py` 或其他算法模块。

## 1. Paper Metadata and Reading Scope

- [P] Xiong 等，*CIVET: Exploring Compact Index for Variable-Length Subsequence Matching on Time Series*，PVLDB 17(9): 2123–2135，2024。DOI 10.14778/3665844.3665845。
- 本地 PDF：`references/CIVET.pdf`，6,210,967 字节。SHA256 `8da6722b7d802cdbf4063f4e7aa0d1c94b8949e9ca0783f72ebc53bda0880668`，与规范 §5.1 相同。
- [V] `https://www.vldb.org/pvldb/vol17/p2123-he.pdf` 返回 HTTP 200，`Content-Length` 也是 6,210,967。本次没有下载远程正文，因此没有做字节级比对。
- 本次阅读范围：§2–§8，包括 Definition 1、4–10，Theorem 1–4，Equation 2–29，Algorithm 1–2，以及 Figure 4–12 和 Table 2 的文字说明。Figure 中的坐标轴文字有一部分因字体编码无法可靠提取，图的结论以正文句子为准。

## 2. Notation and Candidate Space

[P] 期刊页 2124。时间序列 `T = (t_1, ..., t_n)`。子序列 `T_{i,l} = (t_i, ..., t_{i+l-1})`，论文索引从 1 开始，合法起点满足 `1 <= i <= |T|-l+1`。

[D] 代码使用 0-based 起点 `start`，切片为 `T[start:start+length]`。转换是 `start = i - 1`。论文位置 `i` 的值位于 Python 下标 `i-1`。

[P] Problem 1（期刊页 2125）：给定一条序列、闭区间 `[l_min, l_max]` 和整数 `K`，返回 `K` 条长度落在该区间内的子序列，使得结果集之外的任意合法子序列都不会比结果集中的序列更近。距离是 `D_usn`。

[D] 多条独立序列是项目扩展。候选是各序列合法窗口的并集，窗口不能跨序列。`CandidateID = (series_id, start, length)`。

单条长度为 `N` 的序列，长度区间有 `R = hi - lo + 1` 个值。合法候选数是

`C = Σ_{l=lo}^{hi} max(N-l+1, 0)`。

当 `N >= hi` 时，规范 §7.9 的闭式 `C = R*(N+1) - (lo+hi)*R/2` 与这个求和一致。`N < hi` 时先把上限截成 `u = min(hi, N)`；`u < lo` 则数量为 0，否则用 `r = u-lo+1` 和 `r*(N+1) - (lo+u)*r/2`。这是同一个求和的整数闭式，不是新的候选定义。论文复杂度里的 `M = l_max - l_min` 不含 `+1`，所以 `M` 不是 `R`。[P] 期刊页 2128；[D] 规范 A07。

## 3. Uniform Scaling

[P] Definition 4，期刊页 2125：

`q_i^p = q_{ceil(i*n/p)}`，`i = 1, ..., p`。

这是从原序列复制一个已有采样点。它不是线性插值，因为公式没有使用相邻两点的加权平均。它也不是 `floor(j*n/p)`；下面的 `p=2` 例子会取到不同位置。

0-based 下标是 `ceil(i*n/p) - 1`。整数写法 `idx = ((i * n) + p - 1) // p - 1` 与 `ceil` 在正整数上相同。本次手算对 `Q=[0,10,20]` 的三个长度都检查了这个等式。

| p | 1-based `(i, ceil(i*n/p))` | 0-based 下标 | 结果 |
|---|---|---|---|
| 2 | (1, 2), (2, 3) | 1, 2 | [10, 20] |
| 3 | (1, 1), (2, 2), (3, 3) | 0, 1, 2 | [0, 10, 20] |
| 5 | (1, 1), (2, 2), (3, 2), (4, 3), (5, 3) | 0, 1, 1, 2, 2 | [0, 10, 10, 20, 20] |

只缩放 query，不缩放候选 `S`。[P] Definition 6 的文字明确先把 `Q` 变到 `|S|`。因此距离通常不对称：交换 `Q` 和 `S` 会改变被缩放的对象和长度归一化因子。

## 4. Z-Normalization

[P] Definition 5，期刊页 2125：`hat s_i = (s_i - μ_S) / σ_S`。论文没有写 `σ_S` 用总体标准差还是样本标准差，也没有定义 `σ_S = 0`。

[D] 规范 A01：使用总体标准差 `ddof=0`。常量序列映射为全零向量。非常数与常量的距离按该约定处理；近常量不按 epsilon 收成全零。float64 运算仍可能让两个不同输入得到同一个可表示的标准化结果。非有限输入拒绝。这些都不是论文已写明的条款。

标准化必须在缩放之后分别进行。若先标准化再缩放，缩放复制会改变均值和方差，得到的向量不再是目标长度上的 z-normalized query。

## 5. Exact Uniform Scaling Distance with Norm

[P] Definition 1：等长 ED 是 `sqrt(Σ (q_i-s_i)^2)`。

[P] Definition 6：

`D_usn(Q, S) = D(hat Q^{|S|}, hat S) / sqrt(|S|)`。

`D` 可以是 ED 或 cDTW。P0 只使用 ED。[D] P2 才考虑 DTW。

除以 `sqrt(|S|)` 的原因在 Definition 6 之前的段落：较短序列的 ED 更容易偏小。漏掉这层，或改成除以 `|S|` 或 `m`，都不再是 Definition 6。

手算 `Q=[1,2]`，目标长度 4。缩放结果是 `[1,1,2,2]`。均值 `1.5`，总体标准差 `0.5`，标准化结果 `[-1,-1,1,1]`。

| 候选 | 均值 | 总体标准差 | 标准化 | ED | `D_usn` |
|---|---:|---:|---|---:|---:|
| `[4,4,7,7]` | 5.5 | 1.5 | `[-1,-1,1,1]` | 0 | 0 |
| `[7,7,4,4]` | 5.5 | 1.5 | `[1,1,-1,-1]` | 4 | 2 |

第二个距离是 `4/sqrt(4)=2`。形状相反时得到上端距离 2。这与规范 §7.2 的例子一致。上面的表格仍是手算，不是从内核反推出来的。

MATH-001 在 `src/civet/distance.py` 按同一顺序实现了这条距离：先用整数 ceil 缩放查询，再对两侧分别做总体标准差标准化，然后从左到右累加平方差，除以长度并开平方。完全相等的有限序列映射为全零。实测 `distance_ed([1,2],[4,4,7,7])` 为 `0.0`，`distance_ed([1,2],[7,7,4,4])` 为 `2.0`。`[0,10,20]` 对 `[10,20]` 的距离为 `0.0`，反向为 `0.5176380902050415`。`guard_d2` 没有修改，本文件不把这次实现写成剪枝证明。

独立 Oracle 用 `divmod` ceiling、`Fraction` 矩和局部 `Decimal` 开方计算同一条 Definition 6，并按自己返回的 float 排序。当前环境下，常量查询 `[0,0]` 对 `[0,0,1]` 与 `[0,1,2]` 的 Oracle 距离都是 `1.0`，canonical 距离是 `1.0` 和 `0.9999999999999999`。两者 Top-1 的 series id 分别是 10 和 25。这不改变距离定义。

## 6. UPAA and Uniform Segmentation

[P] Definition 7，期刊页 2126。`r_0=0`，`r_i = floor(i*n/m)`，第 `i` 段是 `(s_{r_{i-1}+1}, ..., s_{r_i})`。

[P] Definition 8：每个系数是对应段的均值。印刷的向量末项写成 `μ_k`，段数仍是 `m`。[D] 规范 A02 固定为 `m` 维，并要求 `m <= l_min`。

普通 PAA 固定段长，因此不同长度序列的系数个数不同。UPAA 固定段数 `m`，段长最多相差 1。两者只在长度能被 `m` 整除时使用同一组边界。

`l=5, m=3, X=[1,2,3,4,5]` 的 0-based 边界是 `[0,1,3,5]`：

| 段 | 元素 | 长度 | 均值 |
|---|---|---:|---:|
| 0 | [1] | 1 | 1 |
| 1 | [2, 3] | 2 | 2.5 |
| 2 | [4, 5] | 2 | 4.5 |

五个点各出现一次。`floor` 边界的最后一项是 `floor(m*l/m)=l`，所以不会丢掉尾部，也不会重用尾部。

补充手算：`l=10, m=3` 的边界是 `[0,3,6,10]`，段长 `3,3,4`。

[D] UPAA-001 的 `segment_edges` 用整数 `(j * l) // m` 计算这些边界。`l` 和 `m` 最大都是 512，int64 乘法不会溢出。不使用浮点 `floor`、`linspace`、`round` 或 `np.array_split`。`l=2..512` 的每个 `m=1..l` 都与独立 `divmod` 参考边界一致，共 131327 组。

`upaa` 对每个半开段从左到右累加再除以段长。它不调用标准化。`[1,2,3,4,5]` 在 `m=3` 时的点特征是 `[1, 2.5, 4.5]`；`[1..10]` 在 `m=3` 时是 `[2, 5, 8.5]`。点特征只用于表示和诊断，不是剪枝证书。

### 6.1 逐运算向外舍入

[D] `upaa_interval` 包住的是已经存进 float64 数组的那些实数的段均值，不是某次理想无限精度标准化的输出。单元素段和全体元素相等的段直接使用该值，区间为 `[v, v]`。其余段从 `sum_lo = sum_hi = 0` 开始，对每个输入 `v` 执行

两端都加上同一个输入 `v`，区别只在 `nextafter` 的方向：`sum_lo = nextafter(sum_lo + v, -inf)`，`sum_hi = nextafter(sum_hi + v, +inf)`，

再执行

`lower = nextafter(sum_lo / d_j, -inf)`，`upper = nextafter(sum_hi / d_j, +inf)`。

归纳：第 0 步 `0 <= 0 <= 0`。若前 `t` 个精确值的和落在 `[sum_lo, sum_hi]` 的实数解释之间，则再加上同一个 float64 值后，真实部分和仍落在两侧普通加法结果之间；每次再向外移动一个 ULP，用来盖住这一次 round-to-nearest 加法。正整数除法后再向外移动一个 ULP，得到均值区间。

这个论证依赖 IEEE-754 binary64、round-to-nearest、渐进下溢、`nextafter` 的方向语义，以及 `fastmath=False`。它不是完整剪枝证明。`guard_d2=1e-8` 不参与扩大这些系数。非有限端点抛出 `NumericalError`，不用零盒子代替失败。`|z| > 32` 不截断；这样的表示也不能当作以后的剪枝证书。

## 7. Pair and Set Lower-Bounding Properties

[P] Theorem 1 与 Equation 2–5，期刊页 2126。对等长原始序列，由每段 Cauchy–Schwarz：

`(Σ_{段内} diff)^2 / d_j <= Σ_{段内} diff^2`。

求和得到 `D_ed^2 >= Σ d_j (μ_j(A)-μ_j(B))^2`。因为每段长度至少是 `floor(l/m)`，

`D_ed^2 >= floor(l/m) * Σ (μ_j(A)-μ_j(B))^2`。

这是原始 ED 的下界，两侧序列必须等长，并且 UPAA 必须来自同一对未再缩放的序列。

[D] 规范 §7.4 把该不等式除以长度，得到项目 pair bound：

`LB_pair^2(Q,S) = floor(l/m)/l * Σ (μ_j(hat Q^l)-μ_j(hat S))^2 <= D_usn^2`。

这是项目推导，不是论文编号公式。更紧的 `d_j/l` 加权形式也是项目推导；P0 不把它混进默认公式。

不能把原始长度不同的 `UPAA(Q)` 和 `UPAA(S)` 直接相减当作安全剪枝。Definition 6 要求先把 `Q` 缩放到 `|S|` 再标准化。即使两边长度都能被 `m` 整除，跳过这两步也不再是 Theorem 1 的前提。

[P] Theorem 2 与 Equation 6–9，期刊页 2126–2127。集合下界先把 query 缩放到集合中每条序列的长度，用各系数的最小值和最大值形成盒子，再用 `floor(l_min/m)` 而不是每条序列自己的长度。Equation 8 印刷的是原始 ED，不是 `D_usn`。

## 8. Block Summarization

[P] Definition 9，Equation 10–11，期刊页 2127。Block `Blk(s,l)` 覆盖

`s <= i < s+W` 且 `l <= l' < l+H`。

`W` 是起点步长，`H` 是长度步长。正文说这些矩形连续且不重叠。Equation 10 没有写出序列尾部和 `[l_min,l_max]`，论文明确把边界情形留在公式之外。

[D] 规范使用半开网格：起点 `0,W,2W,...`，长度起点 `lo, lo+H, ...`，再裁剪到合法终点。空块不保存。每个候选的唯一归属是 `(start//W, (length-lo)//H)`。

本次对 `N=7, lo=3, hi=5, W=2, H=2` 的枚举见第 16 节。12 个候选各出现一次，名义矩形 `(4,5)` 为空。INDEX-001 的网格证明和逐候选构建见第 25 节。它不是论文的 ULISSE 构建优化。

## 9. invSAX and Envelope Summarization

[P] Equation 12，期刊页 2127–2128：

`LU^B = (L_1, U_1, ..., L_m, U_m)`。

invSAX 把每个 SAX 符号从高位到低位、按向量位置交错。论文例子：

- `SAX(011,101,001)` 变成 `010100111`。
- Block lower `(00,10,00)`、upper `(01,10,01)` 变成 `001100010001`。

本次用同一规则重算，两个字符串都相同。invSAX 只决定排序，不是下界。INDEX-002 的编码、前缀解码和包含证明见第 26 节。

[P] Definition 10，Equation 13，期刊页 2128。公式

`S_{E_i} = {B_j | (i-1)*ws < j <= min(n, i*ws)}`

是不重叠的连续分组，尾组可以短于 `ws`。同一页正文使用了 sliding window。滑动窗口通常会重叠，公式不会。本项目按公式做不重叠分组，并在 `docs/development/decisions.md` 记录这个用词差异。

`L^E` 和 `U^E` 分别是组内 block 上下界的逐分量最小和最大。Envelope 因此覆盖组内每个 block 盒子，block 盒子覆盖组内每个候选的 UPAA。

## 10. USI Index Structure

[P] §4.3，期刊页 2128。论文按 `SAX(L^E)` 逐个插入 envelope。路径上维护 `iSAX(L^N)` 和 `iSAX(U^N)`。叶节点保存 envelope 的 SAX 与 block 指针，不重复保存原始子序列。

这不是任意包围体层次，也不是只按中心点路由。节点上界必须盖住后代 envelope 的上端。

[P] 论文采用 ULISSE 的高效 block 构建，并用缓冲区分批排序。其 block 构建复杂度写作 `O(M^2 N m / W)`。

[D] 本项目计划使用逐候选构建，按真实候选数 `C` 计费，不声称达到该复杂度。静态批量建树也不是论文描述的逐个动态插入。若最终没有这棵树，交付名称必须是 MVR，不能称为完整 USI。

## 11. Envelope and Node Lower Bounds

[P] Equation 14，期刊页 2128 / PDF 第 6 页：query box 是闭长度区间上 UPAA 系数的最小和最大。2026-11-26 用本机系统解释器里的 PyMuPDF 1.27.2.2 把该页右栏光栅化后，Equation 14 显示为 `L_i^Q = min({μ_i(Q̂^l)})`，`U_i^Q = max({μ_i(Q̂^l)})`，其中 `l` 遍历 `[l_min, l_max]`。帽子标在已经按长度 `l` 缩放的 `Q^l` 上。这与项目技术审查看到的期刊页一致，也与规范 A03 一致：原始查询先均匀缩放，再做 z-normalization，然后才进入 UPAA 和 query envelope。PyMuPDF 不在项目虚拟环境中，渲染图没有留在仓库里。UPAA-001 已按这个顺序实现表示：`prepare_query` 对一次查询调用一次 `prepare_scaled`，该函数再为闭区间中的每个长度分别缩放并标准化；然后取保守 UPAA 区间。query box 是这些有限端点的逐维最小和最大。min/max 只选择已有端点，不再额外扩大一个 ULP。这是 Equation 14 的区间扩展，不是 Equation 15–16 的下界，也没有启用剪枝。

[P] Equation 15–16。`l` 是 envelope 中子序列的最小长度，`l' = floor(l/m)`，`η = l'/(l'+1)`。

`LB_env = sqrt( (η/m) * Σ gap_i^2 )`。

`gap` 使用 SAX 解码后的外端点，而不是原始浮点端点。解码区间必须向外覆盖真实 UPAA 盒子，否则 Equation 18 的第一步不成立。

[P] Theorem 3，Equation 17–21，期刊页 2129。证明链是：

1. SAX 外端点覆盖 envelope 浮点盒子。
2. `f(x)=x/(x+1)` 对正数递增，所以 envelope 的 `η` 不超过任意更长成员的 `floor(|S|/m)/(floor(|S|/m)+1)`。
3. `floor(|S|/m)+1 >= |S|/m`，因此 `η/m <= floor(|S|/m)/|S|`。
4. 区间 gap 不超过该成员标准化 UPAA 的点差。
5. 于是 `LB_env <= D_usn`。

证明正文写 `0 < l_min < |S|`。当 `|S|=l_min` 时，第 2 步是小于等于而不是严格小于。不等式方向仍然成立。

[P] Equation 22 的节点界使用 iSAX 端点。`η'` 使用全局 `l_min`，不是该节点后代的最短长度。因此节点界通常松于用真实最短长度计算的 envelope 界。

[D] 实现比较在平方域进行：`LB_env^2 = (η/m) * Σ gap^2`。这与 Equation 15 在精确算术下同序。显示距离时才开方。浮点保守舍入是规范 §7.3，不是论文定理。

## 12. Algorithm 1

[P] Algorithm 1，期刊页 2129–2130。结果堆 `R_K` 是容量为 `K` 的 max-heap。节点访问堆的注释写 Min-heap，正文却写按下界 descending 排序。若按字面 descending 弹出，第 6 行的提前返回会先看到最大下界，不能证明其余节点都不可能更优。

[D] 规范 A04 采用 min-heap。本次不改变该决定。

伪代码的控制顺序是：

1. 弹出当前下界最小的节点。
2. 若该下界 `>= KThBsf`，论文直接返回并称为 exact。
3. 若访问叶数达到 `maxVisit`，跳出近似阶段。
4. 叶节点上，只有 `LB_env < KThBsf` 才调用 `checkEnv`。
5. 内部节点把子节点按 `LB_node` 压回堆。
6. 近似阶段结束后，按 `sequentialEnvs` 再扫描，条件同样是 `LB_env < KThBsf`。

达到 `maxVisit` 只结束近似种子阶段。论文随后仍进入第 17–19 行。因此只完成种子阶段不能标记为 exact。

[D] `max_visit=0` 表示不做种子阶段，直接 refinement。默认 5 来自论文 §6.1.2。`None` 表示不限制叶访问。这些是已批准的 API 语义。

[P] 第 17–19 行没有排除近似阶段已经检查过的 envelope。内存实现若再扫描会重复计数或重复更新。

[D] 规范 A05 使用 visited 标记。本项目不把内存 refinement 称为只读磁盘一次。

[D] 论文用 `>=` 剪枝。相等距离仍可能有更小的 `CandidateID`，所以项目只有在安全下界严格大于当前第 K 名的安全阈值时才剪枝。见第 16 节 Example G。

## 13. Algorithm 2

[P] Equation 23–26、Theorem 4、Algorithm 2，期刊页 2130。这里的 `l^Q,u^Q,l^S,u^S` 是同一起点、一组长度的点级包络。它们不是 UPAA envelope。

公共前缀长度是该组最短长度。Equation 25 的分母印刷为 `l+H-1`。边界被序列尾部裁剪时，真实最大长度可能更小；使用真实最大长度不会放松下界，使用印刷分母则更松。[D] 规范 §7.6 记录了这一项目推导。

Theorem 4 的证明假设 `σ>0`，并用 `f=(x-μ)/σ` 的偏导选择四个角。`σ=0`、统计相消或区间不能确认时，论文没有给出可用下界。

[D] 这些情况整组下界记 0 并扫描。Algorithm 2 是 P1，默认关闭。

Algorithm 2 第 4 行写 `bsf`，形参名是 `KThBsf`。[D] 规范把二者视为同一阈值。

[P] 在线标准化引用 UCR Suite，用来避免为每个长度重算均值和方差。`E[x^2]-E[x]^2` 在近常量时会相消。[D] 不能证明它覆盖 canonical z-normalization 的舍入误差时，不启用 Algorithm 2。

## 14. DTW Extension — Deferred

[P] Definition 2–3，期刊页 2125；Equation 27–29，期刊页 2131。cDTW 先按 Sakoe–Chiba 带构造 Keogh envelope，再对缩放后的 query 取 UPAA。Definition 3 把距离写成路径的 `arg min`，这给出的是路径而不是距离值。

[D] P0 不实现 DTW。P2 若做，使用最小代价、合法 DP 步，并单独验证。ED 的 `LB_s` 不能剪 DTW。

## 15. Complexity Analysis

[P] 期刊页 2128 与 2130。论文记 `M=l_max-l_min`，候选规模 `O(MN)`，envelope 空间 `O(bMN/(kWH))`，block 构建 `O(M^2 N m / W)`，envelope 排序 `O((MN/(WH)) log(MN/(WH)))`。普通扫描 `O(ws*W*H*l_avg)`，增强扫描 `O(ws*W*(l_avg+(1-α)*H*l_avg))`。

这些复杂度依赖作者的高效 block 构建。它们不是本项目逐候选构建器已经证明的复杂度。[D] 规范 §7.9 另行按 `C` 计算。

## 16. Hand-Worked Verification Examples

临时解释器会话的原始输出如下。会话没有被保存为项目模块。

### Example A

见第 3 节的表。`p=2,3,5` 的结果分别是 `[10,20]`、`[0,10,20]`、`[0,10,10,20,20]`。每个 1-based `ceil` 下标减一后等于整数公式。

### Example B

见第 5 节。`S1` 的 `D_usn=0`，`S2` 的 `D_usn=2`。

### Example C

见第 6 节。`[1,2,3,4,5]` 被 `[0,1,3,5]` 覆盖一次，系数是 `[1, 2.5, 4.5]`。

### Example D

取等长序列 `A=[0,0,0,1,1]`、`B=[1,1,1,0,0]`，`l=5, m=3`。边界仍是 `[0,1,3,5]`。

原始 UPAA 是 `A:[0,0,1]`、`B:[1,1,0]`。原始 ED 是 `sqrt(5) ≈ 2.23606797749979`。Theorem 1 的 `sqrt(floor(5/3)*3)=sqrt(3) ≈ 1.7320508075688772`，小于该 ED。按真实段长加权后得到 `sqrt(5)`，与原始 ED 相等。加权形式不是默认 pair bound。

总体标准化后：

- `A` 的均值 `0.4`，总体标准差 `sqrt(0.24)`，UPAA 约为 `[-0.816496580927726, -0.816496580927726, 1.224744871391589]`。
- `B` 的均值 `0.6`，总体标准差相同，三个系数符号相反。
- 标准化 ED 约为 `4.47213595499958`。
- `D_usn = 2`，因此 `D_usn^2 = 4`。
- 系数差的平方和 `g2 ≈ 11.333333333333332`。
- pair `LB^2 = 1/5 * g2 ≈ 2.2666666666666666`。
- envelope 形式、且不做 SAX 放宽时，`η=floor(5/3)/(floor(5/3)+1)=1/2`，`LB^2 = (1/2)/3 * g2 ≈ 1.8888888888888886`。

检查结果是 `1.8888888888888886 <= 2.2666666666666666 <= 4`。这里比较的是平方量与 `D_usn^2`，没有把 `LB^2` 和 `D_usn` 混在一起。这个 envelope 数使用真实浮点 UPAA 端点；正式 Equation 15 还要把端点向外解码到 SAX，结果只会更松或不变。

### Example E

`N=7`，长度 `[3,5]`，合法候选 12 个：

`(start,length) = (0,3),(1,3),(2,3),(3,3),(4,3),(0,4),(1,4),(2,4),(3,4),(0,5),(1,5),(2,5)`。

`W=2,H=2` 的非空块是：

| 名义矩形 `(s,l0)` | 成员 |
|---|---|
| (0, 3) | (0,3), (1,3), (0,4), (1,4) |
| (0, 5) | (0,5), (1,5) |
| (2, 3) | (2,3), (3,3), (2,4), (3,4) |
| (2, 5) | (2,5) |
| (4, 3) | (4,3) |
| (4, 5) | 空，不保存 |

成员总数 12，没有重复，也没有越过终点 `start+length<=7`。

### Example F

高位优先交错：

- `011,101,001` 的三位依次是 `0,1,0`、`1,0,0`、`1,1,1`，连接为 `010100111`。
- lower/upper 交错符号 `00,01,10,10,00,01` 连接为 `001100010001`。

### Example G

设 `K=1`，两个候选距离都是 `1`，标识分别是 `(series=0,start=0,length=3)` 和 `(series=1,start=0,length=3)`。确定性顺序先看距离，再看标识，所以前者胜出。

若当前堆里只有后者，而另一个候选的下界恰好等于 `1`，按论文的 `>=` 会把它剪掉。下界没有携带标识，不能证明被剪候选的标识更大。因此本项目要求安全下界严格大于当前阈值。相等时必须计算真实距离后再比较完整元组。

## 17. Numerical Correctness Contract

论文证明在实数上成立。以下各项是项目浮点契约，本次没有用内核验证：

- [D] 常量序列变为全零向量；总体标准差；非有限输入抛出错误。
- [D] 先按当前窗口最大绝对值做 2 的幂缩放，再中心化。DEC-003 批准使用 `math.frexp`、`math.ldexp` 和 `math.nextafter`。`np.nextafter` 已有编译 smoke。`np.ldexp` 在 Numba 0.60.0 中不能编译，这只说明该 ufunc 未被此版本支持。
- [D] 剪枝使用向外舍入的区间和 `LB^2`。`guard_d2=1e-8` 的前提是 IEEE-754 round-to-nearest、长度不超过 512、`|z|<=32`、规范运算顺序、没有 BLAS reduction、没有 fastmath、没有 FTZ。前提不满足时关闭剪枝。
- 环境 smoke 只证明相关函数能够编译且与解释器一致。它不是浮点下界证明。

## 18. Known Ambiguities and Implementation Deviations

规范 A01–A11 与本次阅读一致。本次没有新的已批准数学改动。额外记录见 `docs/development/decisions.md`：envelope 的 sliding 用词、Theorem 3 的严格不等号措辞，以及 Algorithm 2 的 `bsf` 名称。

已确定且不应在实现中改写的偏差：

- 多序列、0-based 索引、确定性 tie、严格 `>` 剪枝、visited 标记。
- 本地默认 `W=H=8, ws=4`，不是论文 `[256,512]` 上的 `W=0.1*(l_max-l_min), H=16, ws=(l_max-l_min)/8`。
- 逐候选 block 构建和静态树，不是 ULISSE 高效构建或动态插入。
- P0 不做 DTW 和 Algorithm 2。

## 19. Paper-to-Implementation Mapping

| Paper Section | Journal Page | Definition/Equation/Theorem/Algorithm | Mathematical Meaning | Planned Module | Task ID | Verification Method | Evidence Status |
|---|---:|---|---|---|---|---|---|
| §2.1 | 2124–2125 | Def. 1, 4, 5, 6; Problem 1 | ED、ceil 缩放、z-normalization、除以 `sqrt(l)`、Top-K | `distance.py`, `oracle.py`, `baseline.py` | MATH-001, BASELINE-001, BASELINE-002 | 第 16 节 A/B；`tests/test_distance.py` | [P] 公式已读。实现和交叉验证状态以 `docs/development/progress.md` 为准 |
| §2.1 | 2125 | Def. 2, 3 | cDTW 与 Sakoe–Chiba | `future/dtw` | OPT-001 | 单独 DP oracle | [P] 已读，P2 未做 |
| §3.1 | 2126 | Def. 7, 8; Thm. 1; Eq. 2–5 | floor 分段和原始 ED 下界 | `upaa.py` | UPAA-001 | `tests/test_upaa.py` 的 Fraction 包含和 Theorem 1 手算 | [P] 分段和点均值已实现。Theorem 1 只在测试中用 Fraction 复核，没有变成 `pair_lb2` |
| §3.2 | 2126–2127 | Thm. 2; Eq. 6–9 | 原始 ED 的集合盒子 | `bounds.py` | UPAA-002 | 每个成员覆盖 | [P] 已读；不能直接用于 `D_usn` |
| §4.1 | 2127 | Def. 9; Eq. 10–11 | 不重叠 `W×H` block | `blocks.py` | INDEX-001 | 第 16 节 E | [P] 已读，代码未实现 |
| §4.2.1 | 2127–2128 | Eq. 12; invSAX | 高位交错 | `sax.py` | INDEX-002 | 第 16 节 F | [P] 两个例子重算通过 |
| §4.2.2 | 2128 | Def. 10; Eq. 13 | 每 `ws` 个 block 一个 envelope | `envelopes.py` | INDEX-003 | 尾组、包含关系 | [P] 公式已读；sliding 用词有歧义 |
| §4.3 | 2128 | Fig. 4(c) | 按 `SAX(L^E)` 路由并维护上界 | `usi.py` | INDEX-004 | 父子覆盖 | [P] 已读；静态批量版本是 [D] |
| §5.1 | 2128–2129 | Eq. 14–21; Thm. 3 | query box、`η`、envelope 下界 | `bounds.py` | UPAA-002 | 第 16 节 D；全体成员 | [P] Eq. 14 帽子已在 PDF 第 6 页看到。下界代码和浮点剪枝契约仍未验证 |
| §5.1 | 2129 | Eq. 22 | 全局 `l_min` 的节点下界 | `usi.py` | INDEX-004 | 后代全覆盖 | [P] 已读，树未实现 |
| §5.2 | 2129–2130 | Algorithm 1 | min-heap 种子加顺序 refinement | `search.py` | SEARCH-001, SEARCH-002 | exact ID、`max_visit` | [P] 已读；`>=` 与重复扫描按 [D] 处理 |
| §5.3 | 2130 | Eq. 23–26; Thm. 4; Algorithm 2 | 同起点点级包络 | `filtering.py` | FILTER-001 | 四角、零方差 | [P] 已读，P1 未做 |
| §5.4 | 2131 | Eq. 27–29 | cDTW query envelope | `future/dtw` | OPT-001 | DP 对照 | [P] 已读，P2 未做 |
| §6 | 2131–2134 | Fig. 5–12; Table 2 | 作者 C++ 实验 | `bench.py` | EXP-001–004 | 本地 raw CSV | [P] 已读；不是本项目测量 |

## 20. Open Questions and Human Review Checklist

1. 第二位成员是否同意 Definition 4 的 `ceil`、Definition 6 的 `sqrt(l)`、Definition 7 的 `floor`，以及 Theorem 3 对标准化距离的证明意图。
2. 是否接受 envelope 公式优先于 sliding window 这个词。
3. 是否接受 Theorem 3 在 `|S|=l_min` 时仍使用小于等于。
4. Eq. 14 的帽子已在本地 PDF 第 6 页确认，见第 11 节。不再作为字形待查项。
5. CP-001、CP-002、CP-003 已有决定，见 `docs/development/decisions.md`。论文审查当时没有改 `types.py`。UPAA-001 随后只把 `BoundBox` 和 `QueryCache` 改成 bytes 快照。
6. 作者 `main` 树没有 `CMakeLists.txt`，但 README 要求 `cmake . && make`。构建方式仍是 [U]，不阻塞 paper-only 复现。

## 21. Current API Contract Audit

只读审查 `src/civet/types.py` 与 `tests/test_types.py`。本次没有修改它们。

| Contract | Specification Reference | Implementation Status | Test Coverage | Issue | Recommendation |
|---|---|---|---|---|---|
| `LengthRange` 为闭区间，`2<=lo<=hi<=512` | §7.1 [D]；Problem 1 [P] | 已实现 | 非法边界、布尔值 | 512 是项目上限，不是论文上限 | 保持，最终冻结前复核 |
| `IndexConfig` 默认 `m=8,W=8,H=8,ws=4,b=8,leaf=64` | §11、§16.1 [D] | 已实现 | 默认值测试 | 与论文 `H=16` 和按区间计算的 `W,ws` 不同 | 文档继续标明 local default |
| `1<=m<=lo`，`W,H,ws>=1`，`1<=sax_bits<=8`，`leaf_capacity>=1` | §7.1、§8.2、§11 | 已实现 | 参数化非法值 | 无 | 保持 |
| `k>=1`，method 四个索引模式 | §11；DEC-001 | 已实现 | 非法 method、`k` | exhaustive 不在此配置中 | 保持独立 baseline API |
| `max_visit` 为 `None`、0 或正数 | §8.4；DEC-001 | 已实现 | `-1` 拒绝，0 与 `None` 接受 | 无 | 保持 |
| `certified_pruning=True`，`enhanced_filter=False` | §11 | 已实现 | 默认值测试 | 标志还没有算法可使用 | 留到对应任务 |
| `CandidateID` 0-based，长度 2–512 | §7.1、§7.7 | 已实现 | 边界和 `int64` | 无 | 保持 |
| `Match.key` 为 `(distance, series_id, start, length)` | §7.7 [D] | 已实现 | 相等距离按标识排序 | 不使用容差合并 | 保持 |
| `K>C` 返回全体，空候选返回空 | §7.7 | 穷举基线已测试 | `tests/test_baseline.py` | 索引检索仍未实现 | 保持 exhaustive 独立 API |
| `SearchStats` 六类终端去向之和等于 `C` | §7.7、§11.3 | 类型约束已实现；穷举计数已填写 | 合法、超额，以及 exhaustive 终态 | 索引检索的计数仍未实现 | CP-003。穷举使用操作次数定义 `heap_updates` |
| `SeriesRecord` float64、一维、有限、C-contiguous | §7.1 | 已实现 | dtype、NaN、步长视图 | 只读标志可被 `setflags(write=True)` 重新打开 | CP-001，推迟到 DATA-001，本次不改 |
| 输入数组被复制后锁定 | §11 不可变边界 | 已实现 | 构造后改原字典不会影响 metadata | 外部原数组不会别名到 store | 保持复制语义 |
| metadata 只读 | §11 | 已实现 | 顶层赋值失败 | 嵌套可变对象仍可改 | CP-002，推迟且不阻塞距离 |
| 多序列 ID 严格递增，空 store 合法，空记录非法 | §2 [D]、§15.2 | 已实现 | 乱序、重复、短序列 | 无 | 保持 |
| `QueryCache` 形状和 box 覆盖 | §11 | `prepare_query` 已填写逐长度区间和外包络 | 错长度、窄 box，以及闭区间覆盖 | ndarray 的 shape/dtype 仍可被改写 | 特征正确性见 UPAA-001；剪枝证书留给 UPAA-002 |
| 常量、近常量、`guard_d2`、区间下界 | §7.3 [D] | 常量和距离已实现；`guard_d2` 未改 | `tests/test_distance.py` | 样本误差不是误差定理 | 不得据此启用剪枝 |
| `NumericalError`、`MemoryBudgetExceeded` | §7.3、§17.3、§19.2 | `NumericalError` 由距离模块抛出 | 非有限平方和会触发 | `MemoryBudgetExceeded` 仍无抛出者 | 内存异常留到后续任务 |

`tests/test_types.py` 覆盖配置、冻结、tie、store 和 cache 形状。它不覆盖距离或剪枝。上一阶段的 48 项通过记录不作为本次回归结果；本次结果见 `docs/development/progress.md`。

## 22. Exhaustive Top-K

[D] BASELINE-002 对每个合法窗口计算一次 Definition 6 的 canonical float64 距离，再用 `Match.key = (distance, series_id, start, length)` 取 Top-K。排序键是开方后的 `D`，不是 `D²`。相等距离不按容差合并，较小的 `CandidateID` 优先。

Heap 淘汰只减少保留的结果，不减少 `exact_evaluated`。下界剪枝、early abandoning 和零距离提前返回都没有使用。`guard_d2` 不参与排序。

Oracle 与 canonical 在常量查询 `[0,0]` 上仍可能差 1 ULP：当前 Windows 环境里 canonical 对 `[0,1,2]` 的距离是 `0.9999999999999999`，穷举基线跟随这个 canonical 顺序。Oracle 的 `Decimal` 上下文最高 200 位，用来诊断近并列，不是生产排序，也不是任意精度证明。

## 23. Conservative UPAA Intervals

[D] UPAA-001 完成 Definition 7–8 的表示，并给 Equation 14 的 query envelope 使用保守区间。`prepare_query` 每次调用 `prepare_scaled` 一次。顺序是原始查询、按每个长度缩放、标准化、UPAA 区间。不先标准化再缩放。

Theorem 1 的实数不等式只在 `tests/test_upaa.py` 里用独立 Fraction 段均值复核。`m=l` 时加权段界与等长 ED² 相等。该测试没有创建 `bounds.py`，也没有执行剪枝。No False Dismissals 尚未证明。

一次运行里的 `nextafter(0, +inf)` 探测只说明当前进程的该次调用方向正确。它不证明所有编译路径都满足 IEEE-754 前提。`guard_d2` 的条件推导见 `docs/validation/numerical_audit.md`。那份推导不把本次进程认证成所有环境都可剪枝。

`types.py` 里的 Frozen 是 dataclass 契约用词，不是 API Freeze，也没有第二位组员签字。`SeriesRecord`、`BoundBox` 和 `QueryCache` 的数值缓冲现在由 bytes 持有，普通 `setflags(write=True)` 打不开。ndarray 的 shape、dtype 和 strides 仍可被改写。论文审查表里“只读标志可被重新打开”描述的是当时的 NumPy 自有副本，不是当前 bytes 快照。

## 24. Squared Lower Bounds

[P] Theorem 1 除以长度后得到项目 pair bound：`floor(l/m)/l * Σ gap_j^2`。Theorem 2 的原始 ED 集合界没有除以长度，不能直接当作 `D_usn` 下界。Theorem 3 使用 `t=floor(min_length/m)` 和系数 `t/(m*(t+1))`。`f(x)=x/(x+1)` 在正数上递增，所以成员长度不短于 `min_length` 时，集合系数不超过该成员的 pair 系数。区间 gap 不超过真实段均值之差。因此集合界不超过该成员的实数 `D^2`。`l = min_length` 时同样成立。

Equation 15–16 的论文路径还要把端点解码到 SAX。Equation 22 还要 iSAX 端点。UPAA-002 只对有限数学盒子做向下舍入。`gap_interval`、`pair_lb2`、`box_lb2` 和 `can_prune` 在 `src/civet/bounds.py`。`can_prune` 使用严格大于，guard 只加一次。完整推导和本次测量见 `docs/validation/numerical_audit.md`。这不是端到端 No False Dismissals。

## 25. Block Grid Completeness and Unique Ownership

[D] 这是 INDEX-001 的工程证明，不是论文新增公式。论文 Equation 10 写出名义矩形，不写出尾部和长度范围裁剪。本项目的合法候选仍是 `lo <= length <= hi`、`start >= 0`、`start + length <= N`。不同序列即使数值相同，也用各自的 `series_id` 分开。窗口不跨记录。

对一条序列，网格角点是 `start0 = 0, W, 2W, ...` 和 `length0 = lo, lo+H, lo+2H, ...`。名义矩形是 `start0 <= start < start0+W` 且 `length0 <= length < length0+H`。实际成员还要满足上面的合法条件。空矩形不保存。

完整性与唯一性：合法候选 `(series_id, start, length)` 的归属是

```text
start0 = (start // W) * W
length0 = lo + ((length - lo) // H) * H
```

于是 `0 <= start0 <= start < start0+W`，并且 `lo <= length0 <= length < length0+H`。`length <= hi` 推出 `length0 <= hi`。`start + length <= N` 推出 `start0 + length0 <= N`，所以这个角点本身合法。若另一个网格角点也盖住同一个候选，整数除法给出的商唯一，因此归属唯一。

尾部裁剪只删掉 `length > hi` 或 `start + length > N` 的坐标。那些坐标本来就不是合法候选，所以裁剪不改变合法候选的归属。名义矩形非空，当且仅当 `lo <= length0 <= hi` 且 `start0 + length0 <= N`。这时角点 `(start0, length0)` 就是一个合法成员，其余成员的起点和长度都不会更小。因此该 Block 的真实最短长度就是 `length0`，调用 `box_lb2` 时 `min_length = refs[b, 2]`。不能用 `length0+H-1` 代替它。

单条序列的非空 Block 数是工程计数，不是论文公式：

```text
B = sum((max(0, N-length0+1) + W - 1) // W for length0 in range(lo, hi+1, H))
```

整个 store 再对序列求和。某个非空 Block 的成员数是各长度上 `max(0, min(W, N-length+1-start0))` 的和，长度从 `length0` 到 `min(length0+H-1, hi)`。它不是 `W*H`。

Block 盒子是全部合法成员的 UPAA 区间端点逐维取最小下端和最大上端。每个窗口先独立做 canonical normalize，再做已有的 floor UPAA。不对成员特征取平均，也不把整条序列先标准化再切片。论文的 ULISSE 构建有额外的批量优化；本项目是逐候选 streaming builder，不宣称复现了那个构建复杂度。持久数组是 `O(B*m)`。构建时的临时向量是 `O(hi+m)`。

## 26. SAX, iSAX Prefix, and invSAX

[P] §2.2 用标准正态分位点把实数分成 `A=2^b` 个符号。§4.2.1 和 Equation 12 把 Block 的 lower、upper 先编码，再按 `L1,U1,...,Lm,Um` 从 MSB 到 LSB 交错。Equation 15–16 的 SAX 外端点是闭区间。Equation 22 的 iSAX 前缀解码也是闭区间。

[D] `b` 是位数，`1<=b<=8`。`A=2^b` 是符号个数。断点表长度是 `A+1`，两端是真正的 `-inf` 和 `+inf`，内部是 `norm.ppf(k/A)`。这是分组选择。特征不是正态分布时，分组可能变松，包含关系仍然由同一张表决定。

编码是左闭右开：`breaks[j] <= x < breaks[j+1]`，用 `searchsorted(..., side="right")`。相等的断点进入以该断点为左端的符号。`-0.0` 和 `+0.0` 得到同一个符号。有限值不裁剪到 `[-32,32]`。

`decode_prefix(symbol, depth, breaks)` 的 `symbol` 是已经取好的 `depth` 位前缀，不是完整 `b` 位 code。`depth=0` 且前缀为 0 时返回 `(-inf,+inf)`。`depth=b` 时返回 `(breaks[c], breaks[c+1])`。中间层用 `prefix << (b-depth)` 和 `(prefix+1) << (b-depth)`。父区间的索引范围包含子区间，所以父区间覆盖子区间。

lower 和 upper 分开编码。对每一维，完整深度解码的左端不超过原始 lower，右端不低于原始 upper。因此解码闭区间覆盖原始有限盒子。它可以更宽，不能更窄。断点上的等号也保持这个包含。

论文例子按同一 bit 平面规则得到 `010100111` 和 `001100010001`。invSAX key 只用于排序和以后的分组。key 的差距不是距离，也不能用来删除候选。相同 key 的不同 Block 仍用 `(series_id, start0, length0)` 分开，负数 id 按有符号整数比较。

`±inf` 保留为真正的无穷，不替换成 `-32`、`32` 或其他有限常数。现有 `BoundBox` 仍只接受有限端点，所以解码结果不放进 `BoundBox`。`gap_interval` 可以处理非空扩展实数区间，但只有两个有限内侧端点才做向下减法。`pair_lb2` 和 `box_lb2` 仍使用有限盒子。

## 27. Envelope Grouping and Decoded Set Bound

[P] Definition 10 和 Equation 13 把排序后的 Block 切成宽度 `ws` 的连续组。组与组不重叠，最后一组可以短于 `ws`。Equation 15–16 的集合下界是 `t / (m*(t+1)) * sum(gap^2)`，`t = floor(min_length / m)`。Theorem 3 要求这个下界不超过成员的真实距离平方。

[D] 输入 `BlockTable.refs` 已经按 `(series_id, start0, length0)` 严格递增。Python `sorted` 对 invSAX key 是稳定的，所以相同 key 仍保持这个 ref 顺序。这与按 `(key, series_id, start0, length0)` 排序相同。输入顺序本身不是 invSAX 顺序。排序结果是全部 Block 行号的一个排列。第 `r` 个位置的 Envelope 编号是 `floor(r / ws)`，商唯一，因此每个 Block 恰好进入一个 Envelope。若这张 BlockTable 来自完整正确的 `build_blocks`，再结合第 25 节，每个合法候选也恰好进入一个 Envelope。`build_envelopes` 不接收 `SeriesStore`，所以一张只通过结构检查的表不能单独提供这个前提。

覆盖链：成员的 canonical UPAA 落在它自己的外扩区间里；Block 浮点盒是这些区间的逐维 min/max；Envelope 浮点盒是组内 Block 盒的逐维 min/max；SAX 在完整深度上把这个浮点盒编成左闭右开的符号，再解码成闭区间。闭区间的左端不大于原始下端，右端不小于原始上端。所以

```text
member UPAA ⊆ member interval ⊆ Block box ⊆ Envelope float box ⊆ decoded Envelope box
```

Envelope 的 `min_length` 是组内最小的 `length0`。每个成员长度 `l` 满足 `l >= min_length`。令 `t = floor(min_length / m)`，`u = floor(l / m)`。`t <= u`，并且

```text
t / (m*(t+1)) <= u / (m*(u+1)) <= floor(l/m) / l
```

解码盒比成员区间更宽，所以每一维 gap 不超过该成员的真实系数差。因此实数上的解码 Envelope 下界满足 `0 <= exact decoded LB² <= member real D²`。在 IEEE-754 和逐运算向下舍入的前提下，生产 `decoded_box_lb2` 不超过这个实数下界。这个浮点前提仍待运行环境认证。本次测试覆盖不等于端到端检索证明。

`decoded_box_lb2` 不加 `guard_d2`。`BoundBox` 仍拒绝无穷。解码结果放在独立的 `DecodedBox` 里。invSAX 顺序和 `sequential_env_ids` 是两种顺序：后者按组内最小完整 ref 排列，只用于内存中的确定性细化，不表示磁盘顺序。

## 28. Flat Exact Top-K

[P] Algorithm 1 的 flat refinement 访问全部候选，或在 Theorem 1–3 的下界严格大于当前第 K 个邻居时跳过一组候选。Equation 15–16 给出 pair 与集合下界。排序键是 §7.7 的 `(D, series_id, start, length)`。

[D] 下面四段分别是枚举、heap 不变式、条件浮点剪枝和精确 fallback。测试通过只覆盖已运行的输入，不是对所有输入的无条件证明。

### 完整枚举

`pair` 模式对每个序列、每个 `lo..hi` 中的长度、每个合法起点各生成一次窗口。这与 `candidate_count` 使用的长度优先全集相同。

Block 网格把窗口映射到唯一的 `(start0, length0)`。搜索只遍历表中的非空矩形，并用与构建相同的裁剪循环取出成员。覆盖核对要求这些矩形的整数计数之和等于 `candidate_count`，且 refs 唯一。因此 Block 模式在不剪枝时评分的集合与 pair 相同，而且每个候选只出现一次。

Envelope 是这些 Block 的固定 `ws` 切片。第 `e` 组是行 `[e*ws, min((e+1)*ws, B))`。切片互不重叠并且覆盖 `0..B-1`。`processed` 标记保证每个 Envelope 只有一次终态。所以不剪枝时，Envelope 模式评分的也是同一候选全集。

### Top-K 不变式

每评分一个候选，或把一个 tile 的局部 Top-K 并入全局 heap 之后，heap 里是已经精确评分的候选中 `Match.key` 最小的 `min(k, 已评分数)` 个。

一个 tile 只含同一条序列。局部键 `(distance, start, length)` 与完整键 `(distance, series_id, start, length)` 的顺序一致。局部 heap 的容量是 `min(k, tile 大小)`。被局部淘汰的候选比该 tile 中至少 `k` 个候选更差，因此不可能进入全局 Top-K。局部淘汰不是剪枝。

相等距离不合并。较小的 series id 更优，然后是较小的 start 和 length。`INT64_MIN` 按 Python int 比较。

### 条件剪枝

沿用 UPAA-002 的条件误差界 `E = 2^-30 + 2^-37 + 2^-39`，并且 `2E < GUARD_D2`。设 `R` 是真实存储的 float64 `z` 向量的实数平方距离。对每个当前保留候选 `j`，接受它时计算的 `upper_d2_j >= R_j`。令 `U` 是这些上界的最大值，而不是最差距离的平方，也不是 heap 根上的单个上界。

若 heap 已满，且

```text
LB² > nextafter(U + GUARD_D2, +inf)
```

则在既有条件证明的前提下，该候选的 canonical `D` 严格大于所有当前保留候选，不能进入最终 Top-K。这个结论依赖真实的盒子或 `z`、`abs(z) <= 32`、`l <= 512`、向下舍入的下界、向上舍入的上界，以及 `environment_certified()` 所代表的运行条件。本阶段没有把这些运行条件标成已经认证。`environment_certified()` 仍返回 false，所以上面的剪枝在生产调用里不会执行。

### 精确 fallback

任一剪枝前提不成立时，完整枚举加上 canonical 距离仍然给出 exact 结果。这时 `is_exact = True` 的理由是候选覆盖和精确评分，不是数值剪枝证书。查询抛出异常时不构造 `SearchResult`。

## 29. Static Node Bound

本阶段的树是静态 bulk iSAX 前缀树，不是论文里的动态磁盘 USI。路由只用 Envelope 的 lower SAX。节点上界前缀取后代 upper SAX 的最大值再右移到该维当前深度。因此解码后的节点盒可以宽于 lower routing cell。

对同一套已保存断点，成员、Block、Envelope 和祖先节点满足：

```text
candidate UPAA ⊆ Block box ⊆ decoded Envelope box ⊆ decoded USI node box
```

第一条来自 UPAA-001 的保守区间和 INDEX-001 的逐成员包含。第二条来自 INDEX-003：Envelope 的 lower/upper code 覆盖组内浮点端点，解码后的闭区间覆盖这些端点。第三条是因为节点 lower prefix 是后代 lower code 的高位，节点 upper prefix 是后代 upper code 最大值的高位。前缀单元的右端点不早于其中任一完整符号的右端点，左端点不晚于其中任一完整符号的左端点。父子前缀嵌套，所以父盒也覆盖子盒。节点盒不必等于后代的精确浮点并集，更宽是允许的。

Equation 22 使用全局最短长度，而不是后代的 `min_length`：

```text
t = floor(cfg.lengths.lo / m)
LB_node² = t / (m * (t + 1)) * sum(interval_gap²)
```

`cfg.lengths.lo` 不超过任何合法候选长度。UPAA-002 已经说明，在其舍入前提下，用更短的长度系数不会把下界抬过成员的实数平方距离。节点盒又宽于成员的 UPAA 区间，gap 不会更大。所以

```text
0 <= LB_node² <= member real D²
```

Root 的深度全是 0，解码为全无穷，gap 和 `LB_node²` 都是 0。这个不等式是数学下界，不加入 `guard_d2`。`node_lb2` 本身不调用 `can_prune`。SEARCH-002 的内存搜索在通过全部认证门控后，才把同一个数值交给已有的 `can_prune`。

## 30. USI 搜索的条件论证

这是条件算法说明，不是对任意运行环境的全称证明，也不是“测试通过即无 false dismissal”。

1. 划分。SeriesStore 的合法 CandidateID 由 Block 网格穷尽且唯一覆盖。Block 再被 Envelope 不重叠分组。每张 Envelope 恰好落在一个 USI 叶的 `leaf_env_ids` 区间里。
2. 覆盖。在已记录的 UPAA、Block、Envelope 和前缀解码前提下，`candidate UPAA ⊆ Block box ⊆ decoded Envelope box ⊆ decoded ancestor node box`。Equation 15–16 和 Equation 22 在这些前提下是保守下界，节点系数用全局 `lo`。
3. 安全删除。只有 heap 已满、阈值有限、下界可确认，并且 `LB² > nextafter(U + GUARD_D2, +inf)` 时才删除一组。被删组的任一成员都严格劣于当前保留的 K 个不同候选，以后出现更好的候选也不会让它重新进入 Top-K。相等距离不删除。
4. 预算。`max_visit` 只限制实际展开的非空叶数。没访问到的叶保持未处理，不会被记成已剪。
5. 补全。Refinement 按 `sequential_env_ids` 处理所有仍未终态的 Envelope。每个候选恰有 exact、envelope-pruned 或 node-pruned 之一。
6. 顺序。所有评分使用同一套 canonical 距离和完整 `Match.key`。因此在前提成立时，seed 顺序和 `max_visit` 不改变最终 Top-K。

认证关闭时，正确性来自完整枚举和精确评分，不是剪枝证明。已测输入上的 canonical parity 只说明这些输入，不外推到所有输入。浮点运行环境仍未认证。
