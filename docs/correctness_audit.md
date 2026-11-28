# TEST-001 正确性审计

日期：2026-11-28。这是本机 Windows 运行记录，不是外部 Python 3.13 环境的结果，也不是正式 benchmark。

## 环境

- OS：Windows 10.0.26300，AMD64
- CPU：12th Gen Intel Core i7-12700H（Family 6 Model 154 Stepping 3）
- Python 3.11.9，`\.venv\Scripts\python.exe`
- NumPy 1.26.4，Numba 0.60.0，llvmlite 0.43.0，SciPy 1.13.1，LLVM 14.0.6
- 线程：`OMP_NUM_THREADS`、`MKL_NUM_THREADS`、`OPENBLAS_NUM_THREADS`、`NUMBA_NUM_THREADS` 均为 1
- `fastmath=False`，`GUARD_D2=1e-8`
- 源码身份见 `results/audit/runtime.json` 的 `source_sha256`。这不是 Git commit。

## 独立参考

候选全集在测试里直接按序列、长度、起点枚举，不把生产 `iter_candidates()` 当作唯一参考。

- Layer A：`civet.oracle` 的整数取整、Fraction/Decimal 距离。容差 `1e-10` 只用于距离诊断。
- Layer B：`tests/support_sort.py` 的 canonical full-sort，按完整 `Match.key` 升序。
- Layer C：exhaustive、pair、block、envelope，以及 USI 的 `max_visit` 为 0、1、5、None。

## 本次统一 workload

种子 `20261125`。固定 workload 100 个，Hypothesis examples 100 个，`derandomize=True`，`max_examples=100`，`deadline=None`。

| 项 | 实际值 |
|---|---:|
| workloads_attempted | 200 |
| workloads_completed | 200 |
| canonical_success_workloads | 200 |
| documented_numerical_failure_workloads | 0 |
| candidate_comparisons | 4600 |
| canonical_mismatches | 0 |
| candidate_identity_mismatches | 0 |
| oracle_compared | 1560 |
| oracle_near_ties | 123 |

每个方法的查询数都是 200。123 个 near tie 是距离浮点不完全相同、但仍在诊断容差内；排序仍以 canonical key 为准，没有因此算作成功的 mismatch。

## 下界

真实构建的 pair、block、envelope、USI 索引。每层 1000 次，overshoot 都是 0。比较没有加上 `GUARD_D2`。

| 层 | checks | positive | zero | overshoot | max LB² |
|---|---:|---:|---:|---:|---:|
| pair | 1000 | 1000 | 0 | 0 | 2.149670742755712 |
| block | 1000 | 625 | 375 | 0 | 0.32374388497948986 |
| envelope | 1000 | 423 | 577 | 0 | 0.15225868621838615 |
| node | 1000 | 309 | 691 | 0 | 0.0012753003958584652 |

Algorithm 2 和 DTW 没有实现，没有填写这两层的检查次数。

## 条件剪枝

认证替身在构建前打开，只存在于测试进程。额外完成 100 个非空 workload，其中 32 个 `lo < hi`。全部与 canonical key 一致。

剪枝候选计数：pair 103，block 40，envelope 27，node 9。USI seed 的 node 剪枝计数是 9，`max_visit=0` 的 refinement envelope 剪枝计数是 9。`pruned_start` 仍是 0。一次真实 `can_prune` 事件用 Fraction 核对了 guard 比较。同一查询里每个候选只有一种终态。

生产 `environment_certified()` 仍返回 false。这些剪枝计数来自测试替身，不能写入正式性能实验。

## 结论

已测输入上，八种实际路径的完整键与 Layer B 一致。功能目标保持静态 USI 的 ED 检索。运行环境认证没有完成，所以这不是安全剪枝验收。
