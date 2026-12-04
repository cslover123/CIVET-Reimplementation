# E6 消融结果

日期：2026-11-29。范围：`FUNCTIONAL_NO_PRUNING`。生产剪枝关闭。`runtime_certified_at_start=false`。

本结果比较五种方法在同一数据和同一参数下的构建成本、索引体积和查询耗时。五类剪枝计数都是 0，`exact_evaluated` 等于候选数。查询耗时差异是关闭生产剪枝后的结构与执行成本，不能写成某种剪枝技术带来的加速。

E6 使用 checkpoint `1634b710ff41bc549937db09b0db4c0f862c4051`，源码树 SHA256 `3b2ae217095eb867cbae348ed29b3a567e142c65246be3bc48413c0339806034`。相对 E2/E3 的 `96505de`，`src/civet` 只新增 `extension.py` 并扩展了 workload 加载。`search.py`、`distance.py`、`bounds.py`、`blocks.py`、`envelopes.py`、`upaa.py` 和 `bench.py` 没有修改。E6 的绝对耗时不与 E2/E3 合并成同一实验条件。

## 运行

| 数据集 | Run ID | Config SHA256 | 查询 | Worker | 匹配 |
|---|---|---|---|---:|---:|
| SYN 5k | `20261128T172136Z_12527a30_769ce404` | `12527a30616356a63b04d3051e8237a267bb89c64a01feda576cad5020553a06` | 100 | 10 | 100 |
| GAP 5k | `20261128T172341Z_51c8b9ea_f3c9f6e4` | `51c8b9ea2cad353b5cfea3b27e64f05d4c412ad71bd26e42d81e782e2accb03f` | 100 | 10 | 100 |

两次调度的进程退出码是 0，墙钟约 219.6 秒。两组 `aggregate_usable=true`。200 行查询全部 `ok`/`pass`，`is_exact=true`，`exact_evaluated=total_candidates=163449`。`pruned_pair`、`pruned_block`、`pruned_env`、`pruned_node`、`pruned_start` 都是 0。同一 query 和 repeat 上，五种方法的完整 Match.key 与 exhaustive 一致，mismatch 为 0。

参数：N=5000，长度 [32,64]，m=W=H=8，ws=4，sax_bits=8，leaf_capacity=64，max_visit=5，K=1，每组 10 条已发布 Core 查询，repeats=2，threads=1。查询是各自 Core workload 的前 10 条，没有重新生成。

统计先对同一查询的两次重复取中位数，再对 10 条查询取中位数和完整范围。

## 查询耗时（毫秒）

| 数据集 | 方法 | 中位数 | 最小 | 最大 |
|---|---|---:|---:|---:|
| SYN | exhaustive | 425.8091 | 133.7910 | 467.4768 |
| SYN | pair | 446.5369 | 378.3366 | 472.8733 |
| SYN | block | 489.5984 | 375.6979 | 603.8605 |
| SYN | envelope | 384.4808 | 356.2332 | 410.0981 |
| SYN | usi | 417.2719 | 395.6842 | 631.2843 |
| GAP | exhaustive | 283.4025 | 163.2080 | 300.0147 |
| GAP | pair | 297.9750 | 210.1397 | 314.8525 |
| GAP | block | 377.5418 | 352.5851 | 430.0083 |
| GAP | envelope | 193.6863 | 180.6119 | 216.7294 |
| GAP | usi | 187.2093 | 185.4568 | 229.2381 |

按查询计算的耗时比是 exhaustive 中位数除以该方法中位数。大于 1 表示这次调用返回得更快，同时仍评估了全部 163449 个候选。

| 数据集 | 方法 | 比值中位数 | 最小 | 最大 |
|---|---|---:|---:|---:|
| SYN | pair | 0.9316 | 0.3536 | 1.0896 |
| SYN | block | 0.9206 | 0.2398 | 1.1741 |
| SYN | envelope | 1.0996 | 0.3479 | 1.2436 |
| SYN | usi | 0.9713 | 0.3164 | 1.1814 |
| GAP | pair | 0.9296 | 0.7767 | 1.0257 |
| GAP | block | 0.7395 | 0.3795 | 0.8089 |
| GAP | envelope | 1.4404 | 0.8952 | 1.6611 |
| GAP | usi | 1.4702 | 0.7120 | 1.5676 |

SYN 的 exhaustive 查询中位数是 425.8 毫秒，10 条查询的范围是 133.8 到 467.5 毫秒。这个范围说明该次运行的查询耗时不稳定，比值范围也随之变宽。GAP 上 envelope 和 usi 的中位数比值高于 1，block 的 10 条查询比值都低于 1。

Final Report §6.5 uses the ratio of overall query medians, not the median of paired per-query ratios above. Overall median ratios for Envelope and USI are 1.107 and 1.020 (SYN), and 1.463 and 1.514 (GAP). USI on SYN illustrates the distinction: the paired-ratio median is 0.971, although the overall median ratio is 1.020. No formal candidates were pruned.

## 构建、索引和 RSS

`index_bytes` 按 harness 原值记录。exhaustive 的单元格为空，因为它没有持久索引，构建时间是真实的 0。pair 的索引字节是真实的 0。

| 数据集 | 方法 | 两次 build_ms | index_bytes | 两次 RSS peak |
|---|---|---|---:|---|
| SYN | exhaustive | 0.0, 0.0 | 空 | 154746880, 154783744 |
| SYN | pair | 0.1282, 0.2515 | 0 | 154705920, 154386432 |
| SYN | block | 7879.0309, 7532.2399 | 496000 | 154722304, 154750976 |
| SYN | envelope | 1905.6181, 8764.2944 | 138464 | 155148288, 154816512 |
| SYN | usi | 2169.3465, 9041.2775 | 148304 | 156692480, 156160000 |
| GAP | exhaustive | 0.0, 0.0 | 空 | 154472448, 154669056 |
| GAP | pair | 0.1252, 0.1156 | 0 | 154738688, 154841088 |
| GAP | block | 7686.4603, 1821.3360 | 496000 | 154644480, 154517504 |
| GAP | envelope | 1901.1246, 1978.3874 | 138464 | 155164672, 154787840 |
| GAP | usi | 2057.0821, 2022.0507 | 148499 | 156729344, 156176384 |

两组的 block 数是 3100，envelope 数是 775。构建时间在重复之间波动很大，尤其是 SYN envelope 的第二次和 GAP block 的第一次。这里保留两次原始值。

USI 的 `bound_calls` 中位数：SYN 51，GAP 48（范围 48 到 54）。pair 和 block 的 `bound_calls` 中位数是 0。这些调用计数没有减少候选评估。

USI 的 seed exact 中位数和范围：SYN 19368（17336–31704），GAP 24339.5（18073–39779）。refinement exact：SYN 144081（131745–146113），GAP 139109.5（123670–145376）。每行的 `exact_evaluated` 仍是 163449。

## 原始文件

索引：`results/formal/e6_run_index.json`。

SYN：

- `results/formal/20261128T172136Z_12527a30_769ce404/queries.csv`，SHA256 `0135c767316ff14c2c806c15965b18e26f885236d3860b1fe82431e86c8d1f3b`
- `builds.csv`，`e6cfa53bcd9da4edc7cd5289bd5e08fcb833cacb810d2bb816da81b396599821`
- `matches.csv`，`534c299f54ea5c72c5d813cfea582ce2bf77d01a800256110715c273425dabc7`
- `environment.json`，`a09fcdca932f1bf095e2c2675cf4fe6563e4ebf712905ebcc11b590d0825e96a`

GAP：

- `results/formal/20261128T172341Z_51c8b9ea_f3c9f6e4/queries.csv`，SHA256 `45fe382351f64fba23c71db19b01263965e92edbe38bbc51a8e94c6ba288299e`
- `builds.csv`，`abe4b72f014e20e15b0e2012fa5a0e0ab18e4a53fe4091d4012584b10533aecd`
- `matches.csv`，`1e3b349a4cdaff06a9dd7ab7c27fb67f7394302bff7e48cc1abef7f3dbbe1815`
- `environment.json`，`93bb3969886ebec78a565e88f1df48f0b72e5a5d7a1cd14c1944c57ae0742ad0`

这些结果目录在 `.gitignore` 中，不进入 commit。
