# E2 / E3 实际结果

这些数字来自 `results/formal` 里的四次正式 run。查询时间先对同一条查询的 3 次重复取中位数，再对 20 条不同查询汇总。区分两种比值：`overall_median_ratio` 为 exhaustive 与 indexed 的跨查询中位数之比；`paired_ratio_median` 为每条查询的重复中位数之比，再跨查询取中位数。两者均小于 1 表示相应统计口径下 indexed 较慢。Final Report §6.3 使用前者。

Git commit 是 `96505de01cafc7e00123e9df540972a986b4bb61`。源码树 SHA256 是 `e937c8b0f3441a417f49faa0d6b2750a49e3b845ab158e3297a147bcfb01158b`。四组 `aggregate_usable=true`。`runtime_certified_at_start=false`。生产剪枝状态是 `DISABLED_UNCERTIFIED_ENVIRONMENT`。五个 pruned 字段和 `pruned_total` 都是 0。C=163449，成功查询的 `exact_evaluated=163449`，`is_exact=true`。

该正式运行 checkpoint 的审批记录为 `SINGLE_OWNER`，独立复核状态为 `NOT_PERFORMED`。

## 运行

| 实验 | run_id | 查询 | worker | 匹配 | ok/pass |
|---|---|---:|---:|---:|---|
| E2 SYN 5k | `20261128T140209Z_8b1c2588_cd11d4bb` | 180 | 9 | 180 | 180/180 |
| E2 GAP 5k | `20261128T140408Z_9e35e963_2bb7ab8d` | 180 | 9 | 180 | 180/180 |
| E3 SYN 5k | `20261128T140628Z_9daf2644_7a038541` | 120 | 6 | 1200 | 120/120 |
| E3 GAP 5k | `20261128T140828Z_2de49a1e_2c628dfe` | 120 | 6 | 1200 | 120/120 |
| 合计 |  | 600 | 30 | 2760 | 600/600 |

E3 的 240 个 rank-1 记录与同一 dataset、同一 query 的 E2 exhaustive Top-1 键一致。错误、超时和跳过都是 0。Reference worker 另计，不在这 30 个 method worker 里。

## 查询时间

单位是毫秒。每格是 20 条查询中位数的中位数、均值和范围。

| 运行 | exhaustive | envelope | usi |
|---|---|---|---|
| E2 SYN | 203.05；均值 202.85；176.04–250.93 | 273.03；均值 273.22；246.93–320.03 | 275.14；均值 280.65；233.27–370.06 |
| E2 GAP | 198.44；均值 194.24；149.21–233.93 | 252.57；均值 254.38；218.42–292.40 | 243.37；均值 244.65；215.70–307.05 |
| E3 SYN，K=10 | 363.62；均值 363.54；335.15–400.23 |  | 596.66；均值 596.45；568.10–638.28 |
| E3 GAP，K=10 | 412.11；均值 409.73；261.41–497.43 |  | 630.45；均值 631.12；584.93–682.07 |

E2 SYN 的 paired-ratio median：envelope 0.745，usi 0.716。E2 GAP：envelope 0.792，usi 0.759。E3 SYN 的 usi 是 0.603，E3 GAP 的 usi 是 0.643。E2 GAP 有个别查询的比值略高于 1，20 条的中位数仍低于 1。

Final Report 使用的 overall median ratio：

| Run | Envelope | USI |
|---|---:|---:|
| E2 SYN | 0.744 | 0.738 |
| E2 GAP | 0.786 | 0.815 |
| E3 SYN | — | 0.609 |
| E3 GAP | — | 0.654 |

K=10 中位数相对同数据集 E2 K=1 中位数：SYN exhaustive 1.79 倍，SYN usi 2.17 倍，GAP exhaustive 2.08 倍，GAP usi 2.59 倍。K=1 没有重跑。

## 构建、索引字节和 RSS

Exhaustive 的三次 `build_ms` 都是 0，`index_bytes` 为空。Envelope 和 USI 的三次构建都保留。

| 运行 | 方法 | 三次 build_ms | index_bytes | 三次 RSS sampled peak |
|---|---|---|---:|---|
| E2 SYN | envelope | 3415.60，3116.46，3330.94 | 138464 | 154873856，154697728，155025408 |
| E2 SYN | usi | 2621.09，5140.95，3205.75 | 148304 | 156229632，156139520，156921856 |
| E2 GAP | envelope | 4069.28，3548.10，2235.80 | 138464 | 154828800，154619904，154783744 |
| E2 GAP | usi | 3706.17，2994.82，2598.05 | 148499 | 156643328，156233728，156311552 |
| E3 SYN | usi | 7605.88，7526.79，7613.49 | 148304 | 156749824，156471296，156082176 |
| E3 GAP | usi | 8608.59，7381.22，7986.56 | 148499 | 156332032，155738112，156467200 |

RSS 是 worker sampled peak，不是逻辑索引字节。USI 的 seed exact 中位数，按查询的三次重复再取中位数：E2/E3 SYN 都是 19964，范围 17224–31704；GAP 都是 23261.5，范围 16776–39911。对应 refinement 中位数：SYN 143485，GAP 140187.5。二者相加等于 163449。

## 历史预算快照（E2/E3 结束时）

最终累计预算见 [final experiment summary](../final_experiment_summary.md)，下列数字不是最终剩余预算。

`results/formal/budget_ledger.json` 记录已消耗 475.5 秒。总预算 14400 秒，剩余 13924.5 秒。E6、EXT-001 最低矩阵和 E10 的 701 秒预留还没有释放。

机器可读副本是 `results/formal/core_run_index.json`。
