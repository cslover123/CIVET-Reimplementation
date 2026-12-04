# EXT-001 / E9 分布研究结果

日期：2026-11-29。范围：`FUNCTIONAL_NO_PRUNING`。这是固定规模下的自相关分布研究，没有提出新的索引算法。

研究问题：在数据规模、候选长度、索引参数和查询生成固定时，时间序列自相关如何改变 UPAA Block/Envelope 包络宽度、下界紧致度和检索成本。

原假设是较高自相关可能收窄局部包络并提高下界紧致度。三个 seed 的实测是：包络宽度在 rho=0.95 时更大，下界紧致度也更高，正式查询仍评估全部候选。三个 seed 在宽度和紧致度的方向上一致。查询耗时没有一致地下降。

## 生成

公式：`x[0]=epsilon[0]`，`x[t]=rho*x[t-1]+sqrt(1-rho^2)*epsilon[t]`。epsilon 是标准高斯。随机数发生器是 NumPy 1.26.4 的 `Generator(PCG64)`。

每个 seed 使用 `PCG64(seed)` 生成长度 5256 的数据创新，rho=0 与 rho=0.95 共用这一份，递推后丢弃前 256 点，保留 5000 点。查询使用独立的 `PCG64(seed+1000003)`，每个 seed 10 条长度 48 的创新；同一查询序号在两个 rho 之间共用创新，查询 burn-in 是 0。没有全局 z-normalization。检索仍使用现有的逐窗口标准化。

候选抽样使用 `PCG64(seed+2000003+query_id)`，每个查询 100 个不重复 rank，两个 rho 使用相同坐标。这 100 个样本服务于诊断，不是额外的独立数据集。

数据版本和序列 SHA256 见 `data/manifests/syn_ar1_catalog.json`。Workload 模式是 `paired_ar1`，`generation=paired_ar1`，`self_match_possible=false`。兼容表角色是 `paired_search_store`，表示这些查询用于该序列的检索，查询本身不是从序列切出的窗口。`generator_git_commit` 记录生成时的 HEAD `1634b710ff41bc549937db09b0db4c0f862c4051`。正式 E9 运行的 commit 是随后包含这些 manifest 的 `33bdda8ee59ebefa10b6a3b140cb5bd0ee0e9e0d`。

六个数据集的候选数都是 163449。实测 lag-1 Pearson 相关：

| Seed | rho | lag-1 | 均值 | 总体标准差 | 序列 SHA256 |
|---:|---:|---:|---:|---:|---|
| 101 | 0.00 | 0.009751 | -0.008713 | 1.007469 | `bd0fe891836a43daa5673e4c0f939f125fa48f37422532137c8a7e466e55c1ab` |
| 101 | 0.95 | 0.949550 | -0.062641 | 1.002783 | `99c84c0f2c69736c56efac50dab73de87a35948adc0e5b82a7fd0a683449a91a` |
| 102 | 0.00 | -0.006050 | -0.010836 | 0.993523 | `665a1f54cb24cf3f79420b066485428b4bca412183f08bb38a2c8d543a4d5f04` |
| 102 | 0.95 | 0.953048 | -0.071597 | 1.024455 | `bc7c63e2ab7d5ab0fcc00ea17e8f53f84fe319dc46803618828fa34f6f1e582c` |
| 103 | 0.00 | 0.007926 | -0.009729 | 0.969749 | `bcdf438e1b2ff082ad769e78b2db15197d93eff1b914c390557440ab807f6690` |
| 103 | 0.95 | 0.950261 | -0.060075 | 0.972092 | `c60c82bcf93d9c916387bcf18f3ad573e044283839752fa7cc1dcf7747e77054` |

没有使用 DATA-002 的长度 17、无 burn-in AR(1) fixture。没有改写 SYN、GAP 或已发布 Core workload。

## 正式 benchmark

Commit `33bdda8ee59ebefa10b6a3b140cb5bd0ee0e9e0d`，源码树 SHA256 `5ac4d068390630fa8ee74e5904d9ce8cc34746e54556d19439385a44565c66e4`。相对 E6 的 checkpoint，变化仍限于 workload 兼容声明和扩展生成器。检索数学文件没有变化。

第一次调度在绑定阶段失败：当时 workload 没有声明检索序列，六个目录只记录了 `bind_failed`。修复兼容表后重新运行，进程退出码 0，墙钟约 275.0 秒。成功矩阵是 360 行查询、36 个 method worker、360 行匹配。六组 `aggregate_usable=true`。全部 `ok`/`pass`，`is_exact=true`，`exact_evaluated=163449`，五个剪枝计数为 0，`runtime_certified_at_start=false`。block 和 envelope 的 Match.key 与同一次 exhaustive 一致。

| Seed | rho | Run ID |
|---:|---:|---|
| 101 | 0.00 | `20261128T172853Z_91693895_a38f59dd` |
| 101 | 0.95 | `20261128T172939Z_bfd64b52_8c996040` |
| 102 | 0.00 | `20261128T173024Z_7506b648_98258f47` |
| 102 | 0.95 | `20261128T173109Z_88b93bed_d0cb517a` |
| 103 | 0.00 | `20261128T173153Z_9a41bd75_68a729af` |
| 103 | 0.95 | `20261128T173239Z_2f7c4a27_c5c8bebf` |

查询耗时中位数（毫秒；先对两次重复取中位数，再对 10 条查询取中位数）：

| Seed | rho | exhaustive | block | envelope |
|---:|---:|---:|---:|---:|
| 101 | 0.00 | 127.9357 | 174.0536 | 178.2310 |
| 101 | 0.95 | 126.8546 | 180.0960 | 180.2615 |
| 102 | 0.00 | 127.9362 | 172.9845 | 176.0106 |
| 102 | 0.95 | 129.2324 | 171.9642 | 178.2331 |
| 103 | 0.00 | 130.6862 | 178.7357 | 187.6332 |
| 103 | 0.95 | 127.9108 | 175.0664 | 179.0516 |

exhaustive 构建时间是 0，索引单元格为空。block 的 `index_bytes` 是 496000，两次构建大约 1.76 到 1.96 秒。envelope 的 `index_bytes` 是 138464，两次构建大约 1.97 到 2.14 秒。RSS worker peak 大约 154–156 MB。完整重复值在各组 `builds.csv`。

rho=0.95 减 rho=0 的查询中位数差：block 为 +6.04、−1.02、−3.67 毫秒，envelope 为 +2.03、+2.22、−8.58 毫秒。三个 seed 的中位数分别是 −1.02 和 +2.03 毫秒。正式检索成本没有随自相关一致下降。

## 离线宽度和紧致度

诊断在正式计时之外运行，调用现有 `build_blocks`、`build_envelopes`、`distance_ed`、`box_lb2` 和 `decoded_box_lb2`。它没有打开生产剪枝，也没有把 `environment_certified()` 设为 true。宽度是各维 `U-L` 的平均值。Envelope 宽度取分组后、SAX 量化前的实数包络。解码后的无穷端点单独计数；本次六个数据集的无穷端点都是 0，因此有限宽度均值没有混入无穷值。负宽度计数是 0。

紧致度是 `sqrt(LB2)/D`。6000 个样本的 block 与 envelope 状态都是 `ok`。`D<=1e-12` 的样本数是 0，`LB>D` 超过 `1e-8` 的样本数是 0，负 LB2 的样本数是 0。

Block 数 3100、Envelope 数 775、两类逻辑字节 496000 和 138464 在六个数据集上相同。长度网格固定时，自相关没有改变索引基数。

| Seed | rho | Block 宽度均值 | Block 宽度中位数 | Envelope 宽度均值 | Envelope 宽度中位数 | 紧致度中位数 | 最近邻距离中位数 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 101 | 0.00 | 0.945951 | 0.941007 | 1.392376 | 1.387987 | 0.000000 | 0.847258 |
| 101 | 0.95 | 1.145791 | 1.145894 | 1.902036 | 1.898077 | 0.233265 | 0.481441 |
| 102 | 0.00 | 0.930761 | 0.919150 | 1.361885 | 1.335436 | 0.000000 | 0.851882 |
| 102 | 0.95 | 1.110852 | 1.104072 | 1.847361 | 1.869940 | 0.210693 | 0.527172 |
| 103 | 0.00 | 0.940046 | 0.926279 | 1.394539 | 1.365437 | 0.000000 | 0.851092 |
| 103 | 0.95 | 1.120267 | 1.109580 | 1.859722 | 1.847690 | 0.237940 | 0.437382 |

紧致度中位数来自每个 rho/seed 的 1000 个样本。rho=0 时 envelope 紧致度有 767、768、744 个样本为 0；rho=0.95 时相应是 92、114、104 个。样本中位数为 0 表示至少一半样本的下界是 0，少量样本仍有正值，最大约 0.18 到 0.22。

rho=0.95 减 rho=0，三个 seed 的差值：

| 指标 | Seed 101 | Seed 102 | Seed 103 | 三个 seed 的中位数 | 完整范围 |
|---|---:|---:|---:|---:|---|
| Block 宽度均值 | +0.199840 | +0.180091 | +0.180222 | +0.180222 | +0.180091 到 +0.199840 |
| Envelope 宽度均值 | +0.509660 | +0.485476 | +0.465183 | +0.485476 | +0.465183 到 +0.509660 |
| Envelope 紧致度中位数 | +0.233265 | +0.210693 | +0.237940 | +0.233265 | +0.210693 到 +0.237940 |
| 最近邻距离中位数 | −0.365817 | −0.324710 | −0.413710 | −0.365817 | −0.413710 到 −0.324710 |

独立配对单位是 3 个 seed。60 条查询和 6000 个候选样本只描述这 3 个配对内部的分布。

较高自相关在这 3 个 seed 上都提高了离线紧致度，同时也增大了 Block 和 Envelope 的实数宽度，并降低了真实最近邻距离。宽度变化与“较高自相关收窄局部包络”的预期相反。生产剪枝率仍是 0，离线紧致度没有减少正式查询的候选访问。

## 路径

- 数据和查询：`data/manifests/syn_ar1_catalog.json`，`data/manifests/syn_ar1-v1-*.json`，`data/processed/syn_ar1/`，`data/queries/ar1_s*/`
- 运行索引：`results/formal/e9_run_index.json`
- Seed 指标：`results/formal/extension/seed_metrics.csv`
- 宽度汇总：`results/formal/extension/widths.csv`，SHA256 `92bbc7d209ec94e9d4f76ab8964b74d99e62e8871471cc4b0509e1d5670b967f`
- 宽度向量：`results/formal/extension/widths_s*_r*.npz`
- 紧致度样本：`results/formal/extension/tightness.csv`，SHA256 `f95f737872571fd874b9a01a076c025111be06865da80f3486e80fad4cc9e89f`
- 各组 `queries.csv`、`builds.csv`、`matches.csv`、`environment.json` 位于上表六个 run 目录。

`results/formal` 不进入 Git。本阶段尚未绘图；最终图为 [F7 / Final Report Figure 8](../../figures/f7_distribution.pdf)。

## Final report interpretation (§6.6)

On the fixed offline samples, the median absolute bound rises from zero to 0.319, 0.281 and 0.313 for seeds 101–103. The median sampled canonical distance stays near 1.41 (paired changes approximately −0.001, −0.011 and +0.014). The median nearest-neighbor distance is a different statistic. The aggregate medians support improved tightness and do not establish a sample-wise causal decomposition. Formal E9 evaluates every candidate; this is not a measured pruning benefit.

## Methodology and limitations

Six length-5000 AR(1) series were generated with NumPy 1.26.4 `Generator(PCG64)`. For each seed in {101, 102, 103}, the values rho=0 and rho=0.95 shared one Gaussian innovation sequence of length 5256; the recurrence was applied and the first 256 samples were discarded. Ten length-48 queries per series came from an independent stream, `PCG64(seed+1000003)`, paired across rho by query index, with no query burn-in and no global z-normalization. Search kept the existing per-window normalization. Every series used lengths [32, 64], m=W=H=8, ws=4, 8-bit SAX, K=1, two repeats, and the exhaustive, block, and envelope methods. All 360 timed queries matched the canonical exhaustive key and evaluated all 163,449 candidates; production pruning stayed off and the runtime was not certified. Outside those timed workers, block and pre-quantization envelope widths were summarized by the mean of U−L, and 100 fixed candidate coordinates per query were compared across the paired rho values. Tightness is sqrt(LB2)/D. No sampled distance was below 1e-12, no lower bound exceeded its distance beyond 1e-8, and no decoded envelope axis was infinite. Across all three seeds, rho=0.95 widened both real envelopes and raised median tightness, while also reducing the median nearest-neighbor distance. It did not reduce the number of candidates evaluated.

The independent paired unit is three seeds. The 60 queries and 6,000 candidate samples describe variation inside those pairs. The diagnostic is an uncertified offline measurement and is not evidence that production search visited fewer candidates. Build and query times varied across repeats, E6 and E9 used later checkpoints than the earlier core runs, and the design does not include rho=0.7, USI, a larger N, or a new index.
