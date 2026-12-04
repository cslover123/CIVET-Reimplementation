# 进度

> Historical development record (November 2026). Status, plans, and paths are preserved as recorded; not current release instructions. See the [Final Report](../../report/submission/CIVET_report_final.pdf) and [current documentation index](../README.md).

记录日期：2026-11-26。Git Commit: Not available — no initial commit yet.

## 状态

| 任务 | 状态 |
|---|---|
| ENV-001 | Phase Accepted |
| API-001 | Implemented and Tested, Pending Review |
| PAPER-001 | AUDIT_COMPLETED_PENDING_HUMAN_REVIEW |
| MATH-001 | IMPLEMENTED_AND_TESTED_PENDING_REVIEW |
| DATA-001 | IMPLEMENTED_AND_TESTED_PENDING_REVIEW |
| BASELINE-001 | IMPLEMENTED_AND_TESTED_PENDING_REVIEW |
| BASELINE-002 | IMPLEMENTED_AND_TESTED_PENDING_REVIEW |
| UPAA-001 | IMPLEMENTED_AND_TESTED_PENDING_REVIEW |
| UPAA-002 | IMPLEMENTED_AND_TESTED_PENDING_REVIEW |
| INDEX-001 | IMPLEMENTED_AND_TESTED_PENDING_REVIEW |
| INDEX-002 | IMPLEMENTED_AND_TESTED_PENDING_REVIEW |
| INDEX-003 | IMPLEMENTED_AND_TESTED_PENDING_REVIEW |
| SEARCH-001 | IMPLEMENTED_AND_TESTED_PENDING_REVIEW |
| INDEX-004 | IMPLEMENTED_AND_TESTED_PENDING_REVIEW |
| SEARCH-002 | IMPLEMENTED_AND_TESTED_PENDING_REVIEW |
| TEST-001 | PASSED_PENDING_HUMAN_REVIEW；完整验收仍等待运行认证和人工复核 |
| DATA-002 | IMPLEMENTED_AND_TESTED_PENDING_REVIEW |
| DATA-003 | IMPLEMENTED_AND_TESTED_PENDING_REVIEW |
| DATA-004 | IMPLEMENTED_AND_TESTED_PENDING_REVIEW |
| EXP-001 | IMPLEMENTED_AND_TESTED_PENDING_REVIEW |
| EXP-002 Pilot | COMPLETED_PENDING_REVIEW |
| Formal Experiment Readiness | GATE_OPENED_SINGLE_OWNER |
| Formal Core | COMPLETED_PENDING_REVIEW |
| Core Benchmarks | COMPLETED_PENDING_REVIEW |
| E6 Ablation | COMPLETED_PENDING_REVIEW |
| EXT-001 / E9 minimum | COMPLETED_PENDING_REVIEW |
| E4 Scalability | COMPLETED_PENDING_REVIEW |
| E5 Length range | COMPLETED_PENDING_REVIEW |
| E10 Real query | COMPLETED_PENDING_REVIEW |
| EXP-004 Figures | COMPLETED_PENDING_REVIEW |
| DOC-001 README | DRAFT_PENDING_REVIEW |
| DOC-002 Report | DRAFT_PENDING_REVIEW |
| DOC-003 Video | SCRIPT_ONLY |
| Release checkpoint | LOCAL_ONLY |

PAPER-001 还没有第二位成员签字，所以不能标成 DONE。API Freeze = NOT_FROZEN。Independent Human Review = NOT_PERFORMED。Review Mode = SINGLE_OWNER。MATH-001 Independent Oracle Cross-Validation = PASSED。DATA-001 Independent Candidate Validation = PASSED。这两项来自 BASELINE-001，并在 BASELINE-002 的逐对近并列诊断和随机数值样本上再次通过。它们不是人工签字，也不把 MATH-001、DATA-001、PAPER-001、API-001、BASELINE-001、BASELINE-002 或 UPAA-001 标成 DONE。Production Pruning Path = IMPLEMENTED_GATED。Production Certified Pruning = DISABLED_UNCERTIFIED_ENVIRONMENT。Conditional Pruning Path Tests = PASSED_ON_TESTED_INPUTS。Runtime Environment Certification = PENDING。Optimization Status = PENDING。No False Dismissals 仍未对所有输入证明。INDEX-001 的 Block 表示、INDEX-002 的 SAX/invSAX 和 INDEX-003 的紧凑 Envelope 都已实现并测试，等待人工复核，不能标成 DONE。UPAA-002 的条件误差界已写下，运行环境认证仍是 PENDING。Oracle 的 Decimal 精度上限是 200 位，不是任意精度证明。公式没有改。`guard_d2` 没有改。E6、EXT-001 最低矩阵、E4、E5 和 E10 已经实际运行，生产剪枝仍是 0。详细数字在 `docs/ablation_results.md`、`docs/distribution_study_results.md`、`docs/scalability_results.md`、`docs/length_range_results.md`、`docs/real_query_case.md` 和 `docs/final_experiment_summary.md`。50k、100k、`[32,96]` 和 Algorithm 2 没有运行。

## 环境

- 根目录：`C:\Users\HP\Desktop\硕士\A学期\DSC5003\group work\CIVET`
- 解释器：`C:\Users\HP\Desktop\硕士\A学期\DSC5003\group work\CIVET\.venv\Scripts\python.exe`
- Python 3.11.9，64-bit
- 本地 PDF SHA256 与规范 §5.1 一致
- `requirements-lock.txt` 与本次 `pip freeze --exclude civet` 逐行相同
- `pillow==13.0.0` 和 `python-dateutil==4.0.0` 已安装，`Required-by` 都是 matplotlib

## ENV-001 的历史结果

这是初始化阶段的记录，不是本次重新运行的结果。该阶段最终一次 pytest 为退出码 0、48 passed in 1.12s。负责人已将该阶段标为验收通过。

## PAPER-001 本次证据

- 阅读了论文 §2–§8，并重算缩放、距离、UPAA、下界、候选网格和两个 invSAX 例子。临时计算没有保存成算法模块。
- `https://github.com/CIVET-TS/CIVET` 返回 404。
- `hrxiong/CIVET` 的 `main` 是 `936b0dce28f393993e07e9a01ee1e4d5ce74f23a`。README、GPL-2 LICENSE 和 `test.sh` 已读。没有执行 `test.sh`。树中没有 `CMakeLists.txt`。
- API 只读审查见 `docs/math.md` 第 21 节。没有修改 `types.py`。
- DEC-001、DEC-002、DEC-003 已写入 `docs/decisions.md`。

## PAPER-001 当时的回归

下面是论文审查阶段的历史记录，不是 MATH-001 的结果。单线程变量均设为 `1`。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `.\.venv\Scripts\python.exe -m pip check` | 0 | `No broken requirements found.` |
| `.\.venv\Scripts\python.exe -m compileall -q src tests` | 0 | 无输出 |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= -q` | 0 | `48 passed in 0.96s` |
| `.\.venv\Scripts\python.exe -m pytest -q` | 0 | 48 个通过点，没有失败摘要行 |

## MATH-001 实现记录

`src/civet/distance.py` 提供 `scale_uniform`、`normalize`、`distance_from_z`、`distance_ed`、`upper_d2` 和 `prepare_scaled`。数值内核是 Numba `@njit(fastmath=False, cache=False)`，使用 `math.frexp`、`math.ldexp` 和 `math.nextafter`。没有 Python 回退路径。`NumericalError` 复用 `civet.types.NumericalError`，不在距离模块里另定义一个同名异常。

四个内核在测试进程中的 nopython 签名均为 float64。`fastmath` 为 False。`targetoptions` 里没有 `parallel`。`numba.get_num_threads()` 为 1。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0。

本进程里 `np.nextafter(0.0, 1.0) * 2` 在 NumPy 和一条 `fastmath=False` 的 Numba 乘法中仍是次正规数。最小次正规数的一半本身不可表示，所以不能用那个除法判断 FTZ。这一次探测不能证明以后所有进程都没有 FTZ。

在 125 组诊断样本上，canonical `D^2` 与把实际 float64 的 `z` 当成实数后的 Fraction `D^2` 的最大绝对差是 `1.1056800923802626e-15`。同一批样本里标准化向量的最大绝对值是 `2.712704022884702`。这两个数只是观测，不是 `guard_d2=1e-8` 的理论上界，也没有据此缩小 guard。

测试编写过程中有四次失败，都是测试夹具或断言写错，距离内核没有改算法：

- 反向距离的断言误写成必须大于 1。实测反向距离是 `0.5176380902050415`，与独立高精度参考一致。
- `linspace(-0.5, 1.5) * finfo.max` 溢出成无穷。夹具改为在有限范围内移动一个 ULP。
- Numba 0.60.0 的 `targetoptions` 没有 `parallel` 键。断言改为缺省即非并行。
- 解释器对照循环把长度 3 和长度 2 的向量放在一起。改为等长后再比较。

## MATH-001 本次回归

单线程变量在启动 Python 之前都设为 `1`。0 failed、0 skipped、0 xfailed。没有把上一阶段的 48 项当成这次的新结果。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_distance.py -q` | 0 | `52 passed in 3.33s` |
| `.\.venv\Scripts\python.exe -m pip check` | 0 | `No broken requirements found.` |
| `.\.venv\Scripts\python.exe -m compileall -q src tests` | 0 | 无输出 |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= -q` | 0 | `100 passed in 3.62s` |

`100 = 48` 个原有测试加 `52` 个距离测试。首次 JIT 包含在上述耗时里，不能当作算法性能结论。没有运行正式 benchmark。这是 MATH-001 的历史结果，不是 DATA-001 的结果。

## DATA-001 本次回归

单线程变量在启动 Python 之前都设为 `1`。`numba.get_num_threads()` 为 1。没有复用上面的 100 passed。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_types.py tests/test_data.py -q` | 0 | `69 passed, 1 skipped in 1.86s` |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_distance.py -q` | 0 | `52 passed in 2.63s` |
| `.\.venv\Scripts\python.exe -m pip check` | 0 | `No broken requirements found.` |
| `.\.venv\Scripts\python.exe -m compileall -q src tests` | 0 | 无输出 |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= -q` | 0 | `126 passed, 1 skipped in 3.35s` |

0 failed，0 xfailed。唯一 skipped 是 Windows 拒绝创建符号链接：`WinError 1314`，客户端没有所需特权。路径越界仍由 `..` 测试覆盖。相对上一阶段的 100 passed，本次全量增加了 2 个类型所有权测试和 24 个通过的数据测试，另有 1 个符号链接测试被跳过。

第一次数据和类型测试有 2 个失败，都在测试夹具：工作目录还不存在，以及不完整 series 对象在构造 manifest 时缺少 `n`。生产代码没有因此改候选公式。修复夹具后，上面的命令通过。

`SeriesRecord.values` 的实测标志：与输入 `shares_memory` 为 False，`base` 是 `bytes`，`OWNDATA` 为 False，`writeable` 为 False，`aligned` 和 `C_CONTIGUOUS` 为 True。`setflags(write=True)` 抛出 `ValueError: cannot set WRITEABLE flag to True of this array`。`get_slice` 与该记录 `shares_memory` 为 True。这是 DATA-001 的历史结果，不是 BASELINE-001 的结果。

## BASELINE-001 本次回归

单线程变量在启动 Python 之前都设为 `1`。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0。0 failed，0 xfailed。唯一 skipped 仍是 Windows 符号链接测试，原因 `WinError 1314`。没有把上一阶段的 126 passed 当作这次的新结果。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_oracle.py -q` | 0 | `22 passed in 2.03s` |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_distance.py tests/test_data.py tests/test_oracle.py -q` | 0 | `98 passed, 1 skipped in 5.66s` |
| `.\.venv\Scripts\python.exe -m pip check` | 0 | `No broken requirements found.` |
| `.\.venv\Scripts\python.exe -m compileall -q src tests` | 0 | 无输出 |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= -q` | 0 | `148 passed, 1 skipped in 5.84s` |

同一 Hypothesis 配置重放了 100 个小样本，共比较 406 个候选。最大绝对距离差是 `2.220446049250313e-16`。常量查询的近并列里，canonical 两个距离相差 `1.1102230246251565e-16`。这些是本次观测，不是误差定理。

第一次 Oracle 测试有 2 个失败：长度 2 的两个递增序列在数学上互为仿射，距离是 0，测试误写成必须大于 0.1；另一处要求 Oracle 与 canonical 的候选顺序完全相同，而近并列可以改变顺序。测试改为检查错误缩放模式，以及在距离间隔足够大时才要求顺序一致。Oracle 公式没有改。

## BASELINE-002

状态：IMPLEMENTED_AND_TESTED_PENDING_REVIEW。没有人工复核，不能标成 DONE。API 仍未冻结。

`exhaustive_search` 对每个合法窗口调用一次共享的 canonical 距离：`_normalize_into`、`_sum_of_squares`、`_finalize_distance`。`prepare_scaled` 每次查询只调用一次。Tile 容量是私有常量 4096。局部 heap 在 Numba 内核里，全局 heap 使用 Python `heapq` 和取负后的 Python int。没有下界剪枝，也没有 early abandoning。`heap_updates` 是局部 push/replace 与全局 push/replace 之和，可以大于 `exact_evaluated`。

共享开方辅助函数加入前后，10 组固定输入的 `float.hex()` 逐位相同，其中包括只读随机向量和常量查询的 1 ULP 例子。生产距离没有改。

近并列不再因任意一对相邻距离接近就跳过整个排序。逆序只有在两个实现的绝对误差之和能盖住两侧间隔时才算有解释。无法解释的逆序会使测试失败。本阶段没有这种失败。常量查询的锁定结果仍是 Oracle Top-1 为 series 10，canonical 和穷举 Top-1 为 series 25。

单线程变量在启动 Python 之前都设为 `1`。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0。`get_num_threads()` 为 1。`fastmath` 为 False，没有 `parallel`。0 failed，0 xfailed。唯一 skipped 仍是 Windows 符号链接测试，原因 `WinError 1314`（客户端没有所需的特权）。没有把上一阶段的 148 passed 当作这次的新结果。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_baseline.py -q` | 0 | `18 passed in 3.11s` |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_distance.py tests/test_data.py tests/test_oracle.py tests/test_baseline.py -q` | 0 | `117 passed, 1 skipped in 5.58s` |
| `.\.venv\Scripts\python.exe -m pip check` | 0 | `No broken requirements found.` |
| `.\.venv\Scripts\python.exe -m compileall -q src tests` | 0 | 无输出 |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= -q` | 0 | `167 passed, 1 skipped in 5.53s` |

全量运行的交叉计数：912 个候选做了逐候选距离比较，4438 个候选对做了顺序诊断，867 个顺序差异能被两侧绝对误差之和解释，没有无法解释的逆序。其中 Oracle 随机数值 workload 100 个。Baseline 的 canonical parity workload 100 个，这些 workload 的合法候选总数是 377；其中 80 个小 workload、共 90 个候选再做了 Oracle 比较。Canonical parity failures = 0。

开发诊断，不是正式实验：一条 `N=1000` 的正态序列，query 长度 48，`LengthRange(32, 64)`，`K=10`，种子 20261125，`C=31449`。canonical full-sort 1,220,531,500 ns。首次 exhaustive（含 tile kernel 编译）1,008,695,500 ns。随后三次 warm 运行 24,760,900 ns、24,048,100 ns、24,092,600 ns。首次结果和三次 warm 结果的 Top-K 都与 canonical 完全一致。`exact_evaluated=31449`。DEVELOPMENT_DIAGNOSTIC — NOT FORMAL BENCHMARK。没有写入 `results/formal`。当前没有 CIVET 索引，不能写成 CIVET 相对 Baseline 的加速比。

## UPAA-001

状态：IMPLEMENTED_AND_TESTED_PENDING_REVIEW。没有人工复核，不能标成 DONE。API 仍未冻结。没有 Python interval fallback；两个 Numba 内核都已 nopython 编译。

`segment_edges` 使用整数 `(j * l) // m`。`upaa` 是从左到右的段均值，不标准化。`upaa_interval` 对非常量段的每次加法和最终除法做 `math.nextafter` 向外舍入。`prepare_query` 对闭长度区间的每个长度调用一次 `prepare_scaled`，再取逐维 min/max。没有实现下界或剪枝。

`BoundBox` 和 `QueryCache` 的数值缓冲改为 bytes 快照。`QueryCache.box` 是独立的 `BoundBox`。`_tile_spans` 改为生成器，容量仍是 4096。近并列穷举 Top-1 仍是 series 25，距离 `0.9999999999999999`，`exact_evaluated=2`。

单线程变量在启动 Python 之前都设为 `1`。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0。`get_num_threads()` 为 1。`fastmath` 为 False，没有 `parallel`。0 failed，0 xfailed。唯一 skipped 仍是 `tests/test_data.py::test_group_h_rejects_symlink_that_leaves_processed`。全量 `-q` 不打印原因。随后单独加 `-rs` 复现为 `WinError 1314`（客户端没有所需的特权）。没有新增 skip 或 xfail。没有把上一阶段的 167 passed 当作这次的新结果。

第一次 `tests/test_types.py tests/test_upaa.py` 是 3 failed、67 passed、退出码 1。原因是一维 `reshape` 让 `base` 变成另一层 ndarray，以及收集 `civet.upaa` 后 `hasattr(civet, "upaa")` 为真。修复是一维快照直接返回 `frombuffer`，包导出检查改为 `"upaa" not in civet.__all__`。下面的数字是修复后的运行。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_types.py tests/test_upaa.py -q` | 0 | `70 passed in 22.64s` |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_distance.py tests/test_baseline.py tests/test_upaa.py -q` | 0 | `94 passed in 28.52s` |
| `.\.venv\Scripts\python.exe -m pip check` | 0 | `No broken requirements found.` |
| `.\.venv\Scripts\python.exe -m compileall -q src tests` | 0 | 无输出 |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= -q` | 0 | `193 passed, 1 skipped in 32.28s` |

相对上一阶段全量 167 passed，本次新增 26 个通过测试：UPAA 23 个、类型所有权 2 个、lazy tile 1 个。Hypothesis 100 个例子、351 个段。固定种子规范化向量 170 个段。手算、对抗样本和查询行共 808 个段。Fraction containment failures = 0。合计检查 1329 个段。观察到的区间宽度最小 0.0，最大 `7.777598010072497e-13`。这是这些段上的测量，不是全体输入的定理。Group B 检查了 `l=2..512`、`m=1..l` 的全部 131327 组整数边界，那些检查不是 Fraction 包含。

`_upaa_into` 的 nopython 签名是只读 float64 向量、int64、可写 float64 输出，返回 int64。`_upaa_interval_into` 有两条签名，输入向量分别是只读和可写。`fastmath=False`。没有 fallback。

默认 `LengthRange(32, 64)`、`m=8` 的逻辑载荷是 17024 字节：z 向量 12672，两个边界矩阵各 2112，box 128。这是 `nbytes`，不是 RSS。RSS = Not Measured。

## UPAA-002

状态：IMPLEMENTED_AND_TESTED_PENDING_REVIEW。没有人工复核，不能标成 DONE。API 仍未冻结。

```text
Mathematical Lower Bounds = ESTABLISHED_ON_TESTED_INPUTS
Conditional Floating-Point Proof = ESTABLISHED
Runtime Environment Certification = PENDING
Pruning Decision Component = TESTED_ON_EXPLICIT_DOUBLES
Production Certified Pruning = NOT_INTEGRATED
End-to-End No False Dismissals = NOT_PROVED
```

`environment_certified()` 返回 false。`baseline` 和距离模块都不调用 `can_prune`。正式剪枝保持关闭。

`gap_interval` 对分离区间向下舍入，重叠返回 0。`pair_lb2` 使用 `floor(l/m)/l`。`box_lb2` 使用 `t/(m*(t+1))`，`t=floor(min_length/m)`。手算：`[1,2]` 对 `[7,7,4,4]` 的 pair LB² 是 `3.9999999999999964`。`[0,0,0,1,1]` 对 `[1,1,1,0,0]` 在 `m=3` 时 pair LB² 是 `2.266666666666664`，set LB² 是 `1.8888888888888866`。

1000 个 pair 不等式，overshoot 0。虚拟 Block、Envelope、Node 各 1737 个不重复窗口。小集合 4 个成员，在自身最短长度和更短的 `lo` 上各查一次，计数为 8。`upper_d2` 1006 次，违反 0，`+inf` 1 次。guard 审计 1000 次，最大误差 `6.626182303578541e-13`，小于 `E=9.404175216332078e-10`。模拟剪枝决策 2325 次，剪掉 189 个成员，canonical key 不一致 0。正下界 fixture 实际返回 `can_prune=True`。Hypothesis gap 100 个。

Python 3.11.9，NumPy 1.26.4，Numba 0.60.0，线程数为 1。`fastmath=False`。0 failed，0 xfailed。唯一 skipped 仍是符号链接测试。全量 `-q` 不打印原因；该测试在创建链接失败时跳过，此前单独 `-rs` 为 `WinError 1314`。没有新增 skip。没有把 193 passed 当作这次的新结果。RSS = Not Measured。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_bounds.py -q` | 0 | `18 passed in 5.32s` |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_distance.py tests/test_upaa.py tests/test_bounds.py -q` | 0 | `95 passed in 30.52s` |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_oracle.py tests/test_baseline.py -q` | 0 | `43 passed in 5.16s` |
| `.\.venv\Scripts\python.exe -m pip check` | 0 | `No broken requirements found.` |
| `.\.venv\Scripts\python.exe -m compileall -q src tests` | 0 | 无输出 |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= -q` | 0 | `214 passed, 1 skipped in 34.04s` |

相对上一阶段全量 193 passed，本次新增 21 个通过测试。

## INDEX-001

状态：IMPLEMENTED_AND_TESTED_PENDING_REVIEW。没有人工复核，不能标成 DONE。API 仍未冻结。SAX、Envelope、USI 和正式 search 没有实现。

`build_blocks` 与 `iter_block_ids` 使用裁剪后的 W×H 网格。手算 `N=7`、`series_id=7`、`[3,5]`、`W=H=2`、`m=3` 得到 `C=12`、`B=5`，`counts=[4,2,4,1,1]`，数组载荷 400 字节。名义 `(4,5)` 不保存。100 个固定分区 workload 共 2814 个候选、1108 个 Block，遗漏、重复、越界和计数不一致都是 0。另有 100 个 Hypothesis 小例子通过同一独立集合比较，没有计入这 2814。

真实 Block 包含检查 208 个 Block、1158 次成员检查、1962 个段，漏包 0，端点 min/max 不一致 0。其中手算 fixture 的 12 个成员在全量进程里被检查了两次。真实 Block 下界检查 1017 个成员，overshoot 0，观察到的最大 LB² 是 `1.2960349493020495`。这不是 UPAA-002 的虚拟 1737。

测试内模拟剪枝 32 个 workload、216 次决策，剪掉 5 个非空 Block、9 个候选，canonical key 不一致 0。`certified=False` 的替身剪掉 0 个。正剪枝 fixture 实际剪掉了非空 Block。`environment_certified()` 仍是 false。

开发诊断不是正式 benchmark：一条 `N=1000` 的序列，`LengthRange(32,64)`，`m=W=H=8`，种子 20261125。`C=31449`，`B=600`，数组 `nbytes=96000`，等于 `B*(32+16*m)`。全量进程里这次构建约 0.334 秒，再次构建约 0.322 秒。两者都在同一进程已经调用过内核之后，不含单独的冷启动 JIT。RSS = Not Measured。临时空间是 `float64[hi]` 加四个 `float64[m]`，不保留。

复用的签名：`_normalize_into` 为只读或可写 float64 向量加可写输出，返回 int64。`_upaa_interval_into` 为 float64 向量、int64、两个可写向量，返回 int64。`fastmath=False`。没有新的 Block 内核，也没有 Python 数学 fallback。

UPAA-002 的边界修复后，`tests/test_bounds.py` 是 21 passed。错误 query box `[3,3]` 对真实 `[-1,1]` 区间的 pair LB² 是 `9.999999999999991`，真实距离是 0。`certified=False` 不剪。模拟剪枝决策这次是 2355，剪掉 136 个成员；上一阶段 2325/189 来自 K 与 certified 绑在一起的旧循环，不是这次的数字。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_bounds.py -q` | 0 | `21 passed in 7.47s` |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_blocks.py -q` | 0 | `15 passed in 3.28s` |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_data.py tests/test_distance.py tests/test_upaa.py tests/test_bounds.py tests/test_blocks.py -q` | 0 | `137 passed, 1 skipped in 13.01s` |
| `.\.venv\Scripts\python.exe -m pip check` | 0 | `No broken requirements found.` |
| `.\.venv\Scripts\python.exe -m compileall -q src tests` | 0 | 无输出 |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= -q` | 0 | `232 passed, 1 skipped in 13.87s` |

相对上一阶段全量 214 passed，本次新增 18 个通过测试：bounds 3 个，blocks 15 个。0 failed，0 xfailed。唯一 skipped 仍是既有符号链接测试。这次 `-q` 没有打印跳过原因。没有新增 skip。没有把 214 passed 当作这次的新结果。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0，`get_num_threads()` 为 1。

## INDEX-002

状态：IMPLEMENTED_AND_TESTED_PENDING_REVIEW。没有人工复核，不能标成 DONE。API 仍未冻结。Envelope、USI 和正式 search 没有实现。INDEX-001 仍等待复核。

SAX 编码正确性、前缀解码、解码区间包含和扩展 gap 都在本次测试中通过。运行环境认证、生产剪枝和端到端 No False Dismissals 仍是 PENDING / NOT_INTEGRATED / NOT_PROVED。`environment_certified()` 返回 false。`BlockTable.certified` 仍是 false。`E` 和 `guard_d2` 没有改。

本次 Windows 断点表使用 NumPy 1.26.4、SciPy 1.13.1、little-endian。`b=1` 是 `[-inf, 0.0, inf]`。`b=2` 是 `[-inf, -0.6744897501960817, 0.0, 0.6744897501960817, inf]`。`b=8` 的 SHA256 是 `5eac1be46e47e524852e8a6f1dd23c530d15856b70919d3a85f74b8aa1036467`。八张表的哈希见 `docs/sax_contract.md`。

内部断点邻域检查 1506 次，boundary failure 0。`-0.0` 和 `+0.0` 在 `b=8` 都编码为 128。最小和最大有限 float64 分别编码为 0 和 255。prefix 检查 1012 次，failure 0。`depth=0` 返回真正的 `(-inf, +inf)`。论文 bit 串是 `010100111` 和 `001100010001`，hex 分别是 `00a7` 和 `0311`。key parity failure 0。`m=8,bits=8` 是 16 字节，`m=16,bits=8` 是 32 字节，并检查了 `m=512`。

真实 Block 177 个、成员 771 个。随机有限盒包含检查 1000 维，漏包 0。解码数学参考下界检查 1085 个真实成员，overshoot 0，正下界 212 次。这不是生产 SAX 下界。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_blocks.py tests/test_bounds.py -q` | 0 | `40 passed in 12.74s` |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_sax.py -q` | 0 | `10 passed in 2.50s` |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_upaa.py tests/test_bounds.py tests/test_blocks.py tests/test_sax.py -q` | 0 | `75 passed in 40.93s` |
| `.\.venv\Scripts\python.exe -m pip check` | 0 | `No broken requirements found.` |
| `.\.venv\Scripts\python.exe -m compileall -q src tests` | 0 | 无输出 |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= -q` | 0 | `246 passed, 1 skipped in 55.56s` |

相对上一阶段全量 232 passed，本次新增 14 个通过测试。0 failed，0 xfailed。唯一 skipped 仍是既有符号链接测试。这次 `-q` 没有打印跳过原因。没有新增 skip。没有把 232 passed 当作这次的新结果。Python 3.11.9，Numba 0.60.0，`get_num_threads()` 为 1。RSS = Not Measured。

## INDEX-003

状态：IMPLEMENTED_AND_TESTED_PENDING_REVIEW。没有人工复核，不能标成 DONE。API 仍未冻结。USI 和正式 search 没有实现。INDEX-001 与 INDEX-002 仍等待复核。

`envelope_box` 返回 `DecodedBox`，不是原规范草稿里的 `BoundBox`。这是 CP-004 的暂定选择。`BoundBox` 仍然只接受有限端点。`decoded_box_lb2` 是生产可调用的向下舍入组件，但 `environment_certified()` 仍返回 false，生产剪枝没有开启。

手算常量例子：`C=12`，`B=5`，`E=3`，`env_offsets=[0,2,4,5]`，`env_counts=[6,5,1]`，`min_lengths=[3,3,3]`，`b=2` 的 codes 全是 2，`sequential_env_ids=[0,1,2]`。排序陷阱里正确顺序是 `[0,1]`，按组内第一行排序会得到 `[1,0]`。

随机集成：101 个 workload，1296 个 Block，598 个 Envelope，4637 个候选。missing、duplicate、invalid、count mismatch、sort failure 和 containment failure 都是 0。Fraction 段均值检查 11678 次。`decoded_box_lb2` 调用 599 次，真实成员不等式 4637 次，overshoot 0，最大下界 `1.6410002455812014`，正下界 207 次。

模拟剪枝 32 个 workload、544 次决策，剪掉 11 个 Envelope 和 41 个候选，精确评分 2033 个候选。canonical key mismatch、记账不一致和未认证剪枝都是 0。正剪枝 fixture 为 1，且只出现在测试用的 `certified=True` double 上。

开发诊断，不是正式 benchmark：`C=31449`，`B=600`，`E=150`，BlockTable 96000 字节，EnvelopeTable 28464 字节，断点表 2056 字节。同一次构建的已知工作集估计是 218869 字节。第一次约 1.560 秒，重复约 1.504 秒，都在同一次 pytest 进程里。RSS = Not Measured。`b=8` SHA256 是 `5eac1be46e47e524852e8a6f1dd23c530d15856b70919d3a85f74b8aa1036467`。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_sax.py tests/test_bounds.py -q` | 0 | `32 passed in 8.25s` |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_envelopes.py -q` | 0 | `9 passed in 7.75s` |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= tests/test_upaa.py tests/test_bounds.py tests/test_blocks.py tests/test_sax.py tests/test_envelopes.py -q` | 0 | `84 passed in 40.41s` |
| `.\.venv\Scripts\python.exe -m pip check` | 0 | `No broken requirements found.` |
| `.\.venv\Scripts\python.exe -m compileall -q src tests` | 0 | 无输出 |
| `.\.venv\Scripts\python.exe -m pytest -o addopts= -q -rs` | 0 | `255 passed, 1 skipped in 50.62s` |

相对上一阶段全量 246 passed，本次是 255 passed、1 skipped。新增 9 个通过测试。0 failed，0 xfailed。唯一 skip 是 `tests/test_data.py:421`，原因是 `WinError 1314`，客户端没有创建符号链接的特权。没有新增 skip。没有把 246 passed 当作这次的新结果。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0，SciPy 1.13.1，`get_num_threads()` 为 1。

## SEARCH-001

状态：IMPLEMENTED_AND_TESTED_PENDING_REVIEW。没有人工复核，不能标成 DONE。API Freeze = NOT_FROZEN。Human Review = PENDING。INDEX-001、INDEX-002、INDEX-003 仍是 IMPLEMENTED_AND_TESTED_PENDING_REVIEW。

`environment_certified()` 仍返回 false。因此：

```text
Runtime Environment Certification = PENDING
Production Pruning Path = IMPLEMENTED_GATED
Production Certified Pruning = DISABLED_UNCERTIFIED_ENVIRONMENT
Conditional Pruning Path Tests = PASSED_ON_TESTED_INPUTS
Optimization Status = PENDING
```

Pair 的认证剪枝控制循环是 Python 正确性版本。未认证的精确评分复用 tile 内核。没有实现 USI 或 Algorithm 2。

固定 fixture 与 100 个随机小 workload 的 canonical key mismatch 是 0。近并列 Top-1 仍是 series 25，距离 `0.9999999999999999`。条件路径 30 个 workload、三种模式，false dismissal、遗漏终态和重复终态都是 0。正剪枝 fixture 在每种模式各剪掉 1 个候选、精确评分 1 个。这些剪枝数不是生产实验。

生产诊断，不是正式 benchmark。`environment_certified()` 为 false，三种模式的 pruned 都是 0，`exact_evaluated` 都是 31449，`bound_calls` 都是 0，`uncertified_fallbacks` 都是 1。`C=31449`，`B=600`，`E=150`。Block 数值载荷 96000 字节，Envelope 28464 字节。RSS = Not Measured。同一次 `tests/test_search.py` 里的计时：

| 模式 | 构建秒 | 首次查询秒 | 三次 warm 查询秒 |
|---|---:|---:|---|
| exhaustive baseline |  | 0.0927 |  |
| pair | 0.000110 | 0.1097 | 0.1250, 0.1099, 0.1099 |
| block | 1.671 | 0.1525 | 0.1760, 0.1663, 0.1694 |
| envelope | 1.821 | 0.1515 | 0.1548, 0.1711, 0.1709 |

伪造 SAX code 的本地 `decoded_box_lb2` 是 `8.930729249887868`，真实距离是 0。`exact_search` 拒绝这张表，可信索引仍返回该候选。Envelope 结构审计的三个反例现在抛出 `ValueError`。工作集估计在同一套 `N=1000` 输入上是 329597 字节，不是 RSS。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `pytest -o addopts= tests/test_envelopes.py tests/test_bounds.py tests/test_blocks.py -q` | 0 | `50 passed in 39.83s` |
| `pytest -o addopts= tests/test_search.py -q` | 0 | `14 passed in 13.40s` |
| `pytest -o addopts=` 距离、oracle、baseline、upaa、bounds、blocks、sax、envelopes、search | 0 | `194 passed in 64.22s` |
| `pip check` | 0 | `No broken requirements found.` |
| `compileall -q src tests` | 0 | 无输出 |
| `pytest -o addopts= -q -rs` | 0 | `270 passed, 1 skipped in 65.31s` |

相对上一阶段全量 255 passed、1 skipped，本次是 270 passed、1 skipped。新增 15 个通过测试。0 failed，0 xfailed。唯一 skip 仍是 `tests/test_data.py:421`，原因是 `WinError 1314`。没有新增 skip。没有把 255 passed 当作这次的新结果。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0，SciPy 1.13.1。四个线程变量都是 1，`get_num_threads()` 为 1。外部 Python 3.13 审查数字不是这次 Windows 结果。

## INDEX-004

状态：IMPLEMENTED_AND_TESTED_PENDING_REVIEW。没有人工复核，不能标成 DONE。API Freeze = NOT_FROZEN。Human Review = PENDING。SEARCH-001、INDEX-001、INDEX-002、INDEX-003 仍等待复核。

```text
Runtime Environment Certification = PENDING
Production Certified Pruning = DISABLED_UNCERTIFIED_ENVIRONMENT
USI Search = NOT_IMPLEMENTED
Optimization Status = PENDING
```

修复前，本地 dtype 改写复现为：`verify_flat_index` 接受 int64 视图；未认证搜索返回 series 2、距离 0；认证替身搜索返回 series 1、距离 1.0，`exact_evaluated=1`，`pruned_block=1`。修复后，两种 `certified_pruning` 都抛出 `ValueError`。构建认证和查询认证必须同时成立，Block/Envelope 才能走条件剪枝。Pair 区间失败先看状态，记一次 `bound_calls`，不读未初始化缓冲。Envelope 中途异常会关闭 `SearchState`。新增 30 个可变长度条件 workload：pair/block/envelope 剪枝候选数是 47/1/0，错误 Top-K、遗漏、重复和 false dismissal 都是 0。这仍是 test-only 条件路径。

静态树不是动态磁盘 USI。节点下界已计算，节点剪枝和 Algorithm 1 未实现。`exact_search(method="usi")` 仍拒绝。

开发诊断，不是正式 benchmark。同一 `N=1000`、seed `20261125` 的真实表重新测得 `C=31449`，`B=600`，`E=150`，Envelope 数值载荷 28464 字节。RSS = Not Measured。树构建时间只计 `build_usi`。

| leaf_capacity | V | root children | leaves | overflow | max occupancy | max prefix | path | tree bytes | combined bytes | 构建秒 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 4 | 106 | 9 | 57 | 0 | 4 | 5 | 10 | 8090 | 36554 | 0.009919 |
| 16 | 32 | 9 | 20 | 0 | 16 | 3 | 6 | 3280 | 31744 | 0.006134 |
| 64 | 14 | 9 | 11 | 0 | 51 | 2 | 3 | 2110 | 30574 | 0.004047 |

三种容量的静态工作集上界都是 220781 字节，因为它按 `V<=2E+1` 估计，不随实际叶容量变化。Root `LB²=0`。抽查最大样本下界约 `0.03611633284664242`。100 张人工 SAX 表做了 4707 次前缀和包含检查。60 个真实 workload 的覆盖失败数是 0。1650 次 Fraction 节点-成员不等式，overshoot 0，正下界 459 次，最大观测下界 `0.7689030160424006`。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `pytest -o addopts= tests/test_blocks.py tests/test_envelopes.py tests/test_bounds.py tests/test_search.py -q` | 0 | `69 passed in 12.18s` |
| `pytest -o addopts= tests/test_usi.py -q` | 0 | `10 passed in 5.97s` |
| `pytest -o addopts= tests/test_sax.py tests/test_envelopes.py tests/test_bounds.py tests/test_search.py tests/test_usi.py -q` | 0 | `71 passed in 12.01s` |
| `pip check` | 0 | `No broken requirements found.` |
| `compileall -q src tests` | 0 | 无输出 |
| `pytest -o addopts= -q -rs` | 0 | `285 passed, 1 skipped in 23.44s` |

相对上一阶段全量 270 passed、1 skipped，本次是 285 passed、1 skipped。新增 15 个通过测试。0 failed，0 xfailed。唯一 skip 仍是 `tests/test_data.py:421`，原因是 `WinError 1314`。没有新增 skip。没有把 270 passed 当作这次的新结果。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0，SciPy 1.13.1。四个线程变量都是 1。

## Git

`git init -b main` 退出码 0。INDEX-004 结束时 `git status -sb` 仍是 `## No commits yet on main`，工作区文件全部未跟踪。`git rev-parse HEAD` 没有 SHA。本次没有 add、commit 或 push。Git Commit: Not available — no initial commit yet.

## 当前状态说明（2026-11-28）

下一节「尚未解决」和其后的「建议顺序」是 INDEX-004 结束时写下的快照，原文保留。不要把它们读成现在的状态。目录越界已在 TEST-001 修复：`data` 或 `data/processed` 本身是 symlink 或 junction 时拒绝加载。TEST-001 功能审计已经完成，状态是 `PASSED_PENDING_HUMAN_REVIEW`。DATA-002 的本地合成数据已经生成。DATA-003 已发布 UCI household power 的三个时间前缀，状态是 `IMPLEMENTED_AND_TESTED_PENDING_REVIEW`。DATA-004 已发布固定 Core、Pilot 和 tiny smoke 查询，状态是 `IMPLEMENTED_AND_TESTED_PENDING_REVIEW`。EXP-001 的 benchmark harness 已实现并完成本机 E0 与 1k smoke，状态是 `IMPLEMENTED_AND_TESTED_PENDING_REVIEW`。EXP-002 的 pilot 和 E1 校准已经完成，状态是 `COMPLETED_PENDING_REVIEW`。Formal Experiment Readiness 仍是 `NOT_READY`，Formal Core 是 `NOT_STARTED`。RSS 采样已在小型夹具上再次核对，正式实验准备状态仍不是 READY。运行认证仍是 PENDING，生产剪枝仍关闭。API Freeze 仍是 `NOT_FROZEN`。

## 尚未解决

1. 第二位成员尚未复核论文、API、MATH-001、DATA-001、BASELINE-001、BASELINE-002、UPAA-001、UPAA-002、INDEX-001、INDEX-002、INDEX-003、SEARCH-001、INDEX-004 和 SEARCH-002。API 不能标成最终冻结。这些任务都不能标成 DONE。USI best-first seed 和 exact refinement 已实现，仍待复核。生产认证剪枝仍然关闭。
2. Issue A：FlatIndex 和 USI 的公开入口现在拒绝 dtype 或 shape 改写。`BoundBox` 和 `QueryCache` 的 bytes 快照仍不阻止修改这些属性。算法不得改这些属性。
3. Issue B：`data/processed` 若是指向外部的目录链接，当前检查可能放行。留到 DATA-002/003。WinError 1314 的跳过没有变成通过。
4. Issue C：`raw_sha256` 的文档已改成必需字段，值可为 null 或合法 SHA256。loader 行为没改。
5. CP-003：flat exact 检索已经按终态等式填写计数。`heap_updates` 仍是局部和全局 heap 操作次数之和。SEARCH-002 的 USI 查询把 `pruned_node` 计入终态和，`pruned_start` 仍是 0。
6. 近并列：Oracle Top-1 与 canonical Top-1 在常量查询例子上不同，原因是 1 ULP，候选集合相同。穷举基线跟随 canonical。
7. 没有初始 commit。
8. `guard_d2` 的条件证明见 `docs/numerical_audit.md`。它依赖列出的 IEEE-754 前提。运行环境认证仍是 PENDING。诊断容差和 200 位 Decimal 不是这份证明。
9. `|z| > 32` 的有限向量可以形成 UPAA 或 Block 表示。`BlockTable.domain_ok` 这时为 false，`certified` 仍必须为 false，不能当作剪枝证书。
10. SAX 无穷端点进入 `DecodedBox`，不进入 `BoundBox`。`box_lb2` 仍只接受有限盒子。`decoded_box_lb2` 已接入 Envelope 搜索的条件路径，生产环境未认证时不剪枝。内容指纹不是 manifest hash。静态内存估计不是 RSS 证明。Pair 认证剪枝的 Python 控制循环还没有做成优化内核。

## 阻塞

Oracle、canonical 距离和候选全集没有未解释的遗漏或数学错误。1 ULP 排序差异已记录。已测 pair/set 下界没有实数 overshoot，`upper_d2` 没有低估。验收仍等待人工复核。生产认证剪枝因为环境未认证而关闭。已测输入上的条件路径没有 false dismissal，这不是全输入证明。

## 建议顺序

1. 人工复核 SEARCH-001 的 dtype 修复、构建认证门控，以及 INDEX-004 的前缀树和 Equation 22。INDEX-001、INDEX-002、INDEX-003 仍在同一复核队列里。
2. 人工复核 SEARCH-002 的 Envelope 身份绑定、best-first seed 和 exact refinement。复核通过后再考虑 TEST-001。本阶段没有自动开始 TEST-001、Algorithm 2 或正式实验。
3. 不把测试替身的剪枝比例写成生产实验，不把 `environment_certified()` 改成 true，不开始正式实验。

若仍要补第一次 checkpoint，可使用：

```text
bootstrap: establish CIVET environment and provisional public contracts
```

BASELINE-002 的建议提交信息：

```text
BASELINE-002: implement tiled canonical exhaustive Top-K search

Reuse per-length query caches and shared distance kernels.
Maintain bounded local/global heaps and exact candidate accounting.
Validate strict canonical parity and independent oracle consistency.
```

本次没有执行 commit 或 push。

UPAA-001 的建议提交信息：

```text
UPAA-001: implement uniform segmentation and conservative UPAA features

Build per-length canonical query intervals and enclosing query boxes.
Harden feature cache ownership and verify exact Fraction containment.
Preserve canonical search behavior and bounded candidate enumeration.
```

UPAA-002 的建议提交信息：

```text
UPAA-002: implement conservative squared lower bounds and audit pruning safety

Validate pair and set bounds against exact rational references.
Audit canonical rounding error, upper thresholds, and fail-closed pruning.
Preserve deterministic Top-K ordering and existing search contracts.
```

SEARCH-001 的建议提交信息，本次没有执行：

```text
SEARCH-001: implement flat canonical Top-K search

Integrate pair, block and envelope lower-bound paths.
Verify index provenance and exact candidate accounting.
Preserve deterministic ties and fail-closed pruning.
```

INDEX-003 的建议提交信息，当时没有执行：

```text
INDEX-003: build compact non-overlapping SAX envelopes

Group blocks by deterministic invSAX ordering.
Preserve candidate counts, offsets and exact minimum lengths.
Store breakpoint identity and conservative decoded envelope bounds.
Keep production pruning disabled pending runtime certification.
```

INDEX-002 的建议提交信息，本次没有执行：

```text
INDEX-002: implement SAX encoding and arbitrary-width invSAX keys

Generate deterministic Gaussian breakpoints and decode iSAX prefixes.
Validate conservative endpoint coverage and paper bit examples.
Preserve stable block ordering and fail-closed numeric contracts.
```

INDEX-001 的建议提交信息，本次没有执行：

```text
INDEX-001: implement streaming block construction and exact candidate partitioning

Build clipped non-overlapping grids and conservative UPAA boxes.
Store compact immutable block arrays and verify every member.
Preserve canonical arithmetic and fail-closed pruning contracts.
```

## SEARCH-002

状态：IMPLEMENTED_AND_TESTED_PENDING_REVIEW。没有人工复核，不能标成 DONE。API Freeze = NOT_FROZEN。Human Review = PENDING。Runtime Environment Certification = PENDING。Production Certified Pruning = DISABLED_UNCERTIFIED_ENVIRONMENT。Algorithm 2 = NOT_IMPLEMENTED。此前任务仍等待复核。

USI Best-first Seed = IMPLEMENTED。Exact Refinement = IMPLEMENTED。Canonical Parity = PASSED_ON_TESTED_INPUTS。Node Pruning Path = IMPLEMENTED_GATED。Conditional Pruning Tests = PASSED_ON_TESTED_INPUTS。

修复前，本地把手工表 A 换成同配置的表 B 后，`node_box` 接受并给出 `lower=[-inf, 0]`、`upper=[0, +inf]`，`node_lb2` 返回 `0.6666666666666661`，只有 `verify_usi` 拒绝。`lower_codes.dtype = bool_` 时 `node_box` 同样接受。修复后公开入口在解码前拒绝。构建认证改为构建前和构建后都必须为真。真实 `environment_certified()` 仍返回 false。

可信搜索只接受 `build_usi_index` 产生的 `USIIndex`。未认证生产诊断重新测量 `C=31449`、`B=600`、`E=150`、`V=32`。`pruned_node=0`，`pruned_env=0`，`exact_evaluated=31449`。`max_visit=None` 时 `bound_calls=31`，这是 advisory 优先级，不是剪枝。RSS = Not Measured。这不是正式 benchmark。

条件认证的 40 个随机 workload 里，节点剪枝候选总数是 1，Envelope 剪枝候选总数是 1，各有 1 个 workload 出现。手算 Fixture A 在认证替身下 `pruned_node=1`、`exact_evaluated=1`；同一数据在真实未认证环境下 `exact_evaluated=2`，剪枝为 0。固定随机 workload 100 个，Hypothesis examples 100 个，mismatch 为 0。

本次 Windows 结果，线程变量均为 1。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0，SciPy 1.13.1。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `pytest -o addopts= tests/test_search.py tests/test_usi.py tests/test_envelopes.py tests/test_bounds.py -q` | 0 | 62 passed in 14.08s |
| `pytest -o addopts= tests/test_usi_search.py -q` | 0 | 22 passed in 9.56s |
| 联合 distance 到 usi_search | 0 | 232 passed in 35.43s |
| `pip check` | 0 | No broken requirements found |
| `compileall -q src tests` | 0 | 无输出 |
| `pytest -o addopts= -q -rs` | 0 | 308 passed, 1 skipped in 27.46s |

唯一跳过仍是 `tests/test_data.py:421` 的 WinError 1314。0 failed，0 xfailed。

`git status -sb` 仍是 `## No commits yet on main`，工作区未跟踪。`git rev-parse HEAD` 没有 SHA。本次没有 add、commit 或 push。Git Commit: Not available — no initial commit yet.

## TEST-001 本次证据

功能审计在已测输入上通过，运行认证没有通过。`Core Freeze Candidate = FUNCTIONAL_NO_PRUNING`。`Core Functional Target = USI_STATIC_ED`。生产 `environment_certified()` 仍返回 false。详细计数在 `docs/correctness_audit.md` 和 `docs/runtime_certification.md`。

本次 Windows 结果，线程变量均为 1。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0，SciPy 1.13.1。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `pytest -o addopts= tests/test_search.py tests/test_usi.py tests/test_usi_search.py -q` | 0 | 52 passed in 11.05s |
| `pytest -o addopts= tests/test_end_to_end.py tests/test_runtime_certification.py -q` | 0 | 18 passed in 28.85s |
| `pip check` | 0 | No broken requirements found |
| `compileall -q src tests` | 0 | 无输出 |
| `pytest -o addopts= -q -rs` | 0 | 327 passed, 1 skipped in 94.11s |

唯一跳过仍是 `tests/test_data.py:422` 的 WinError 1314，没有写成通过。0 failed，0 xfailed。加入域内交叉之前的一次全量是 326 passed, 1 skipped in 44.75s；上表是包含该检查后的最终结果。

`git status -sb` 仍是 `## No commits yet on main`。`git rev-parse HEAD` 没有 SHA。本次没有 add、commit 或 push。Git Commit: Not available — no initial commit yet.

## DATA-002 本次证据

本地 PCG64 高斯随机游走已生成 N=5000、20000、50000，种子都是 20261125。较短序列是较长序列的前缀。tiny fixture 和空 store 已由生产 `load_store` 读入。没有下载真实数据，没有正式 benchmark。TEST-001 功能审计仍然通过。运行认证仍未完成，生产剪枝仍关闭。上一阶段 RSS 采样 4505600 字节记为 `RSS_MEASUREMENT_UNVERIFIED`。

本次 Windows 结果，线程变量均为 1。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0，SciPy 1.13.1。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `pytest -o addopts= tests/test_data.py tests/test_synthetic.py -q -rs` | 0 | 37 passed, 1 skipped in 9.12s |
| `pip check` | 0 | No broken requirements found |
| `compileall -q src tests scripts` | 0 | 无输出 |
| `pytest -o addopts= -q -rs` | 0 | 339 passed, 1 skipped in 100.27s |

唯一跳过仍是 `tests/test_data.py:422` 的 WinError 1314。0 failed，0 xfailed。没有把上一阶段的 327 passed 当作这次的结果。

`git status -sb` 仍是 `## No commits yet on main`。`git rev-parse HEAD` 没有 SHA。本次没有 add、commit 或 push。Git Commit: Not available — no initial commit yet.

SEARCH-002 的建议提交信息，本次没有执行：

```text
SEARCH-002: integrate USI best-first seed and exact refinement

Bind trusted envelope and tree identity.
Visit nodes by deterministic squared-bound priority.
Preserve unique candidate dispositions and exact Top-K.
Keep certified pruning fail-closed.
```

## DATA-003 本次证据

UCI household power 已下载并发布 N=5000、20000、50000 三个时间前缀。dataset id 是 `gap_uci`。通道是 `Global_active_power`，单位 kW。这不是论文 GAP 10M，也没有把序列补到 10M。Appliances 没有下载。已验证的 SYN 文件没有重新生成。生产剪枝仍关闭。没有运行正式 benchmark。

下载命令退出码 0，第一次尝试成功，UTC `2026-11-28T01:23:21Z`。压缩包 20,640,916 字节，本机 SHA256 `9f84b46ade8a2d8e1286ec4b2b6c2987a45a755c59f263be3b3b3d10dfbda3ff`。成员 `household_power_consumption.txt` 132,960,755 字节，本机 SHA256 `4259c9d7ece5dbee9ab8d53682baac68d791c864f0f64a52b4043cb3b90894b7`。没有发布者 checksum。第二次 fetch 是 `status=reused`，`download_utc` 没有变。

前缀统计不是全文件统计。N=50000 只扫描到源文件第 50006 行。五个 `?` 行是 6841、6842、19726、19727、41834。N=5000 的 C=163449 与单条长度为 5000 的公式相同，数组和 processed SHA256 都与 SYN 不同。N=20000 的 C=655347，N=50000 的 C=1643796，都低于 2,000,000。128 点 smoke 的 canonical、exhaustive、pair、block、envelope、usi 完整键一致，`environment_certified=False`。

本次 Windows 结果，线程变量均为 1。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0，llvmlite 0.43.0，SciPy 1.13.1。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `pytest -o addopts= tests/test_data.py tests/test_synthetic.py tests/test_real_data.py -q -rs` | 0 | 49 passed, 1 skipped, 1 warning in 12.30s |
| `pip check` | 0 | No broken requirements found |
| `compileall -q src tests scripts` | 0 | 无输出 |
| `pytest -o addopts= -q -rs` | 0 | 351 passed, 1 skipped, 1 warning in 103.86s |

唯一跳过仍是 `tests/test_data.py:422` 的 WinError 1314，没有写成通过。0 failed，0 xfailed。warning 来自测试故意写入同名 zip 成员。没有把上一阶段的 339 passed 当作这次的结果。

`git status -sb` 仍是 `## No commits yet on main`。`git rev-parse HEAD` 没有 SHA。本次没有 add、commit 或 push。Git Commit: Not available — no initial commit yet。

## DATA-004 本次证据

固定查询已经生成并可由 `load_workload` 直接加载。Core 是 SYN 5k 与 GAP 5k 各 20 条，`master_seed=20261125`，`query_length=48`，`noise_ratio=0.05`。Pilot 从真实 1k 前缀各抽 5 条，`master_seed=20261124`。Tiny smoke 有 5 条 E0 查询和 1 条长度 47 的正确性查询。没有生成 appliances workload，没有运行正式 benchmark，没有实现 Algorithm 2，也没有开启生产剪枝。

抽样是 `LengthRange(32, 64)` 上全部合法窗口的不放回均匀抽样，rank 顺序是 `series_id, length, start`。噪声标准差是 `0.05 * population_std(source_window)`。查询保持原始尺度。`environment_certified()` 仍返回 false。`RSS_MEASUREMENT_UNVERIFIED` 继续留到 EXP-001。

1k SYN version 是 `v1-dbbca89f9e3e69d0`，1k GAP version 是 `9f84b46ade8a-a729d5208e3a`。它们不是 5k 身份的截断别名。已有 5k、20k、50k manifest 文件哈希在发布后没有变化。Core 查询在 20k 和 50k 上的源窗口逐位相同；在 1k 上 SYN 和 GAP 都只有 `query_id` 1、6、15 的 `self_match_possible` 为 true。Pilot 与 Core 的查询文件哈希和源窗口三元组都没有交集。第二次独立进程对五个 workload 都是 `status=reused`，哈希不变。

Tiny smoke 的 oracle、canonical、exhaustive、pair、block、envelope、usi 对照里，优化方法完整键 mismatch 为 0，`explained_reversals` 为 0，`is_exact` 为 true，CP-003 终态计数等于候选总数。没有保存 ground truth。

本次 Windows 结果，线程变量均为 1。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0。契约见 `docs/workload_contract.md`。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `pytest -o addopts= tests/test_workload.py tests/test_data.py tests/test_synthetic.py tests/test_real_data.py -q -rs` | 0 | 60 passed, 1 skipped, 1 warning in 21.44s |
| `pip check` | 0 | No broken requirements found |
| `compileall -q src tests scripts` | 0 | 无输出 |
| `pytest -o addopts= -q -rs` | 0 | 362 passed, 1 skipped, 1 warning in 104.37s |

唯一跳过仍是 `tests/test_data.py:422` 的 WinError 1314，没有写成通过。warning 来自测试故意写入同名 zip 成员。没有把上一阶段的 351 passed 当作这次的结果。0 failed，0 xfailed。

`git rev-parse HEAD` 仍然没有 SHA。`generator_git_commit` 是 null。本次没有 add、commit 或 push。

## EXP-001 本次证据

Benchmark supervisor、worker、CLI、ground truth cache 和原始结果目录已经实现，并在本机实际运行。距离、UPAA、下界、索引、搜索和 `GUARD_D2` 没有修改。没有实现 Algorithm 2，没有开启生产剪枝，没有写入 `results/formal`，也没有开始 EXP-002。

Loader 在重算聚合哈希和 sidecar 后拒绝四个外部反例：重复 `query_id`、`source_length` 超出声明范围、`workload_version=bogus`、`noise_std=-1`。修复前，这四类篡改在合法 workload 目录下会被接受。版本仍按已存储字段计算，五份已发布 workload 的身份没有改写。`O_EXCL` 回退被记为单写入者限制。`real_data.py` 的尾部缺失统计反例 deferred，没有重新发布 GAP。

E0 成功运行是 `results/pilot/20261128T075040Z_c569dac9_9b94fbb5`。候选数 C=692。80 行全部 `ok`/`pass`，其中 75 行是五条 E0 查询、三种 K、五种方法，另外 5 行是长度 47 的 K=1。`exact_evaluated=692`，`pruned_total=0`。`certified_pruning_requested=true`，`runtime_certified_at_start=false`。Oracle 完整排序诊断是 4152 个候选、1,434,516 对、100,802 次已解释反转。同一配置更早的一次运行在截断 Top-K 上误报 oracle 失败，该目录保留为 `20261128T074837Z_c569dac9_e9a66e06`，不进入验收。

SYN 1k smoke 是 `20261128T075151Z_efbb0246_15bf1a60`，GAP 1k smoke 是 `20261128T075219Z_47d25328_5d39858c`。两者都是 25 行 `ok`/`pass`，C=31449，剪枝总数为 0。没有运行 5k 及以上矩阵。

RSS 对照：0 字节 hold 的构建阶段 RSS 为 104,751,104；32 MiB hold 的峰值为 138,108,928，差值 33,357,824。子进程 PID 出现在进程树中。超时、硬限制和崩溃夹具的 leftovers 为空。本机不再标记 `RSS_MEASUREMENT_UNVERIFIED`。正式实验准备状态仍不是 READY：没有 Git commit，人工复核未完成，运行认证仍是 PENDING，实验范围只到 E0 和 1k smoke。

本次 Windows 结果，线程变量均为 1。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0，llvmlite 0.43.0，SciPy 1.13.1。契约见 `docs/benchmark_contract.md` 和 `docs/resource_monitoring.md`。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `pip check` | 0 | No broken requirements found |
| `compileall -q src tests scripts` | 0 | 无输出 |
| `pytest -o addopts= -q -rs` | 0 | 374 passed, 1 skipped, 1 warning in 170.33s |

唯一跳过仍是 `tests/test_data.py:422` 的 WinError 1314。warning 仍是测试故意写入的同名 zip 成员。0 failed，0 xfailed。没有把上一阶段的 362 passed 当作这次的结果。修复测试期望之前，同一套件曾有 2 failed；那两次失败来自版本字段的拒绝顺序和测试夹具变量，不是搜索结果错误。

`git status -sb` 仍是 `## No commits yet on main`。`git rev-parse HEAD` 退出码 128。本次没有 add、commit 或 push。

## EXP-002 本次证据

Harness 的 P0 审查项已经修复并有回归测试。距离、UPAA、下界、索引、搜索和 `GUARD_D2` 没有修改。没有实现 Algorithm 2，没有开启生产剪枝，没有写入 `results/formal`，也没有开始 EXP-003 或 EXT-001。

Reference cache 升到 schema 2。三个反例——文件名正确但内部 `query_sha256` 错误、实际 C=3 但缓存声明 C=0、单个 NaN 距离——现在都拒绝。C 由 store 独立计算。整数类型不允许布尔、浮点或字符串被 `int()` 静默转换。旧缓存不覆盖。Reference 计算移到受监督 worker。`query_end` 到达时立即落盘。构建成功和 worker 最终状态分开记录。查询窗口没有 RSS 样本时字段为 null。`source_window_present` 同时核对坐标和窗口字节。`run_schedule` 的软限制会挡住更高 `scale_rank`，硬限制和正确性失败停止后续配置。`formal_release_status()` 仍是 `ready=false`。

E0 回归是 `results/pilot/20261128T083610Z_c569dac9_b9910d6f`。C=692。80 行全部 `ok`/`pass`。`exact_evaluated=692`，`pruned_total=0`。`runtime_certified_at_start=false`。Oracle 完整排序仍是 4152 个候选、1,434,516 对、100,802 次已解释反转。`git_commit` 为 null，`repository_status` 为 `NO_INITIAL_COMMIT`，与当时的真实 Git 状态一致。EXP-001 的 1k smoke 没有改名为 E1。

E1 验收运行，按 SYN 1k、GAP 1k、SYN 5k、GAP 5k 调度，`run_schedule` 退出码 0：

| 规模 | run_id | C |
|---|---|---:|
| SYN 1k | `20261128T083706Z_ec49c565_cd7b3dbc` | 31449 |
| GAP 1k | `20261128T083727Z_f4ec054d_055f3368` | 31449 |
| SYN 5k | `20261128T083749Z_e7829cf6_62d21b9b` | 163449 |
| GAP 5k | `20261128T083832Z_555e06f2_8e1b83ff` | 163449 |

12 个 method worker、60 条计时查询全部 `ok`/`pass`。成功查询的 `exact_evaluated=C`，`pruned_total=0`。运行认证仍是 false。开始时可用 RAM 约 9.9–10.1 GiB，高于 8 GiB 预检。没有触发软限制、硬限制、超时或正确性失败。五条查询不报告 p95。规划和实测分开写在 `docs/experiment_plan.md` 与 `results/pilot/budget_plan.json`。E2、E3、E4 配置已验证，没有执行。

RSS 对照在修复后重跑，见 `results/audit/rss_exp002.json`。32 MiB 与 0 字节 hold 的构建阶段差值是 33,214,464 字节。child PID 在进程树中。`sample_failures` 现在会计入，不再报成 0。

本次 Windows 结果，线程变量均为 1。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0，llvmlite 0.43.0，SciPy 1.13.1。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `pip check` | 0 | No broken requirements found |
| `compileall -q src tests scripts` | 0 | 无输出 |
| `pytest -o addopts= -q -rs` | 0 | 386 passed, 1 skipped, 1 warning in 232.94s |

唯一跳过仍是 `tests/test_data.py:422` 的 WinError 1314。warning 仍是测试故意写入的同名 zip 成员。0 failed，0 xfailed。没有把上一阶段的 374 passed 当作这次的结果。

`git status -sb` 仍是 `## No commits yet on main`。`git rev-parse HEAD` 退出码 128。本次没有 add、commit 或 push。EXP-002 不能标成 DONE。

## EXP-002 放行门槛本次证据

本阶段只修 harness 校验、reference 进程清理和正式放行计算，并修正 E9/E10 计划。距离、UPAA、下界、索引、搜索和 `GUARD_D2` 没有修改。没有实现 Algorithm 2，没有开启生产剪枝，没有写入 `results/formal`，也没有开始 E2、E3、EXP-003 或 EXT-001。

`formal_release_status()` 现在按 Git、源码树、lock、配置哈希和批准记录计算。本机调用结果是 `ready=false`，原因是 `no_head` 和 `missing_approval`。`docs/formal_release_approval.json` 不存在。模板 `docs/formal_release_approval.template.json` 不是批准。测试夹具不能给本仓库放行。

E0 回归是 `results/pilot/20261128T092335Z_c569dac9_605bd046`，CLI 退出码 0。80 行全部 `ok`/`pass`。其中 75 行 `timing_set=true`，5 行是 query 6、长度 47、K=1 的附加正确性记录。C=692，成功查询 `exact_evaluated=692`。五个剪枝字段和 `pruned_total` 都是 0。`runtime_certified_at_start=false`，`production_pruning_status=DISABLED_UNCERTIFIED_ENVIRONMENT`。重复终端、遗漏、reference 键不一致和非法候选身份都是 0。Oracle 仍是 4152 个候选、1,434,516 对、100,802 次已解释反转。`git_commit` 为 null，`repository_status` 为 `NO_INITIAL_COMMIT`。上一份 E0 `20261128T083610Z_c569dac9_b9910d6f` 和四份 E1 验收目录都还在。E1 没有重跑：这次没有改计时窗口、构建或查询执行。

五份已发布 workload 的 version、聚合哈希和 manifest 文件哈希与 `docs/workload_contract.md` 一致。56 个查询 npy 的 SHA256 与各自 `query_sha256` 一致。SYN 1k、SYN 5k、GAP 1k、GAP 5k 和 tiny correctness 的 manifest 文件哈希没有变化。

本次 Windows 结果，线程变量均为 1。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0，llvmlite 0.43.0，SciPy 1.13.1。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `pip check` | 0 | No broken requirements found |
| `compileall -q src tests scripts` | 0 | 无输出 |
| `pytest -o addopts= tests/test_bench.py -q -rs` | 0 | 28 passed in 125.81s |
| `pytest -o addopts= -q -rs` | 0 | 393 passed, 1 skipped, 1 warning in 233.35s |
| `python -m civet.cli bench --config configs/smoke.json --out results/pilot` | 0 | run `20261128T092335Z_c569dac9_605bd046` |

唯一跳过仍是 `tests/test_data.py:422` 的 WinError 1314。warning 仍是测试故意写入的同名 zip 成员。0 failed，0 xfailed。没有把上一阶段的 386 passed 当作这次的结果。

`git status -sb` 仍是 `## No commits yet on main`。`git rev-parse HEAD` 退出码 128。本次没有 add、commit 或 push。负责人还没有授权 staging。EXP-002 Pilot 仍是 `COMPLETED_PENDING_REVIEW`。Formal Experiment Readiness 仍是 `NOT_READY`。Formal Core 仍是 `NOT_STARTED`。EXP-002 不能标成 DONE。

## EXP-002 放行准备本次证据

本阶段补上累计正式墙钟和正式 run 的身份快照。距离、UPAA、下界、索引、搜索和 `GUARD_D2` 没有修改。没有实现 Algorithm 2，没有开启生产剪枝，没有创建 `docs/formal_release_approval.json`，没有写入 `results/formal`，也没有执行 E2 或 E3。

`results/formal/budget_ledger.json` 会在正式调度开始后记录已消耗墙钟。新的调度读取这份记录，不把累计时间清零。启动 worker 前核对剩余预算，并把 worker deadline 限制在剩余预算内。E6、EXT-001 最低矩阵和 E10 合计保留 701 秒；开始执行其中一项时只释放该项。CLI 的正式入口调用 `run_schedule`。缺少 `requirements-lock.txt` 时放行结果包含 `missing_lock`。正式 run 保存批准文件快照和 SHA256，并在每个 worker 前后核对 Git、源码树、lock、规范配置哈希、配置文件哈希、数据、workload、查询和批准文件。身份变化时 `aggregate_usable=false`，后续调度停止。带 `fault`、`protocol_fault` 或其他 kind 的任务不会作为正式 worker 启动。

本提示没有给出负责人的 Git 姓名、邮箱、组员复核原文或范围接受记录。因此没有执行 `git add` 或 commit。`git rev-parse HEAD` 退出码仍是 128。`formal_release_status()` 对 E2/E3 四份配置的结果是 `ready=false`，原因是 `no_head` 和 `missing_approval`。

E0 回归是 `results/pilot/20261128T131541Z_c569dac9_ef6d54b7`，CLI 退出码 0。80 行全部 `ok`/`pass`。75 行 `timing_set=true`，5 行长度 47。C=692，`exact_evaluated=692`。五个 pruned 字段和 `pruned_total` 都是 0。`runtime_certified_at_start=false`。`git_commit` 为 null，`repository_status` 为 `NO_INITIAL_COMMIT`。上一份 E0 和 E1 验收目录都还在。E1 没有重跑。

本次 Windows 结果，线程变量均为 1。Python 3.11.9，NumPy 1.26.4，Numba 0.60.0，llvmlite 0.43.0，SciPy 1.13.1。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `pip check` | 0 | No broken requirements found |
| `compileall -q src tests scripts` | 0 | 无输出 |
| `pytest -o addopts= tests/test_bench.py -q -rs` | 0 | 32 passed in 98.72s |
| `pytest -o addopts= -q -rs` | 0 | 397 passed, 1 skipped, 1 warning in 135.86s |
| `python -m civet.cli bench --config configs/smoke.json --out results/pilot` | 0 | run `20261128T131541Z_c569dac9_ef6d54b7` |

唯一跳过仍是 `tests/test_data.py:422` 的 WinError 1314。warning 仍是测试故意写入的同名 zip 成员。0 failed，0 xfailed。没有把上一阶段的 393 passed 当作这次的结果。

EXP-002 Pilot 仍是 `COMPLETED_PENDING_REVIEW`。当时 Formal Experiment Readiness 仍是 `NOT_READY`，Formal Core 仍是 `NOT_STARTED`。下面的 Core 运行发生在这次记录之后。

## EXP-002 Core 本次证据

本地 checkpoint 是 `96505de01cafc7e00123e9df540972a986b4bb61`。批准文件在这个 commit 之外。`formal_release_status()` 对四份 E2/E3 配置返回 `ready=true`，`review_mode=SINGLE_OWNER`，`independent_human_review=NOT_PERFORMED`。没有独立组员复核。生产剪枝仍关闭。

E2 和 E3 已实际写入 `results/formal`。四组都是 `aggregate_usable=true`。查询 600 行全部 `ok`/`pass`，`is_exact=true`，`exact_evaluated=163449`，五个 pruned 字段都是 0。method worker 30 个，匹配 2760 行。E3 的 240 个 Top-1 与同一 dataset/query 的 E2 exhaustive Top-1 一致。详细数字在 `docs/core_benchmark_results.md`。累计正式墙钟 475.5 秒。E4 未运行，整个 EXP-002 不能标成 DONE。这次结果文档写在 checkpoint 之后，不在该 commit 里。

## E6 与 EXT-001 本次证据

针对性测试命令是 `.venv\Scripts\python.exe -m pytest tests/test_extension.py -q --tb=line`。退出码 0，6 passed。没有重跑完整 pytest，也没有重跑 E0、E1、E2、E3。

E6 checkpoint 是 `1634b710ff41bc549937db09b0db4c0f862c4051`。E9 正式运行 checkpoint 是 `33bdda8ee59ebefa10b6a3b140cb5bd0ee0e9e0d`。从 `96505de` 到后者，`src/civet` 只改变 `workload.py` 并新增 `extension.py`。批准文件仍在 commit 之外，`independent_human_review=NOT_PERFORMED`。`formal_release_status()` 在两次正式调度前对所运行配置返回 `ready=true`。

E6 两个 run 共 200 行查询、20 个 worker、200 行匹配，全部通过，候选数 163449，剪枝计数 0。E9 第一次绑定失败并留下六个 `bind_failed` 目录；修复兼容表后的六个 run 共 360 行查询、36 个 worker、360 行匹配，全部通过。离线诊断 6000 个样本没有出现 `LB>D`、负宽度或无穷端点。较高自相关在三个 seed 上都增大了实数包络宽度，同时提高了离线紧致度。正式查询仍评估全部候选。

累计正式墙钟 961.326 秒。账本已释放 `e6` 和 `e9`，`e10` 的 17 秒预留仍保留。剩余约 13438.7 秒。E4、E5、E10 和 Algorithm 2 没有运行。

## E4、E5、E10 与 EXP-004 本次证据

针对性测试是 `.venv\Scripts\python.exe -m pytest tests/test_formal_stats.py -q --tb=short`，退出码 0，5 passed。没有重跑已完成的 E0–E3、E6、E9，也没有修改检索实现。

E4/E5/E10 的 commit 是 `8a8b162826ac975579e402906cb14d152e8a6b65`。源码树哈希与 E9 相同。`formal_release_status()` 在运行前对这六份配置返回 `ready=true`。Independent Human Review 仍是 `NOT_PERFORMED`。

E4 三个规模的候选数是 31449、163449、658449。E5 是 84337 和 163449。E10 Top-5 在两次重复和两种方法上一致。全部成功行的剪枝计数为 0。20k 在实测外推低于规模门槛后才运行。累计正式墙钟 1388.248 秒。六次 E9 `bind_failed` 仍保留，不计入成功矩阵。图由 `scripts/make_figures.py` 从原始 CSV 生成。50k、100k、`[32,96]` 和 Algorithm 2 没有运行。

## DOC-001 至 DOC-003 初稿

E10 的 `exact_source_match` 与半开区间重叠分开记录。Rank 1 重叠 45 点，Rank 2 重叠 42 点，都不是完全相同的来源窗口。针对性测试是 `pytest tests/test_formal_stats.py -q --tb=short`，退出码 0，6 passed。正式 match CSV 没有改，E10 没有重跑。

F1–F8 用同一批原始 CSV 重新生成。保存时包含标题边距。`docs/report.md`、`docs/report_evidence.md`、`README.md`、`docs/video_script.md` 和 `docs/video_demo_steps.md` 是初稿。视频没有录制，仓库没有 push，课程作业没有提交。

## 本地 release checkpoint

完整 pytest 是 `.venv\Scripts\python.exe -m pytest -o addopts= -q -rs --tb=line`。结果是 2 failed，407 passed，1 skipped，1 warning，177.76 秒。两个失败来自对当前仓库的正式门禁断言：仓库已有 HEAD，并且磁盘上有未纳入本次 commit 的 `docs/formal_release_approval.json`。检索测试没有失败。

`civet.cli validate --config configs/smoke.json` 返回 `status=ok candidate_count=692 queries=6`。小型 benchmark 写入 `results/pilot`。`generate_queries.py --preset all` 在已有 workload 上停止，没有改查询文件。16 份 manifest 的 SHA256 校验通过。证据压缩包是仓库根目录的 `CIVET_experiment_evidence.zip`，1,268,761 字节，SHA256 `e0329c2804aca4b9aaaa6cb34544768899ae5462f7775fafbf98f1515984b290`。原始 `results/formal` 没有改。没有 push。

## 正式门禁测试隔离

`tests/test_bench.py` 的两个失败来自对当前仓库的假设：仓库已有 HEAD，磁盘上又有未跟踪的批准文件。测试改为在临时 Git 仓库中分别构造无 HEAD、无批准文件和批准 commit 不匹配。生产放行条件没有放宽。

专项测试 `tests/test_bench.py` 是 32 passed，150.11 秒。随后在 commit `b13d7fd5762976db23b2ee96aabc5af55c417117` 上运行完整 pytest，退出码 0：0 failed，409 passed，1 skipped，1 warning，295.53 秒。跳过仍是 WinError 1314。warning 仍是故意写入的重复 zip 成员。证据包大小和 SHA256 没有变化。脱敏副本的字节哈希不能写成原始 provenance 哈希。Git 历史中的作者邮箱在公开仓库中可见，历史没有重写。没有重跑正式实验，没有 push。
