# TEST-001 运行环境认证

日期：2026-11-28。决定是部分证据，不是通过。

```text
Runtime Environment Certification = PENDING
Production Certified Pruning = DISABLED_UNCERTIFIED_ENVIRONMENT
Runtime Certification Candidate = 未达到 READY_FOR_REVIEW
```

`environment_certified()` 仍固定返回 false。没有环境变量、CLI 或跨进程永久标记可以打开它。

## 证明

条件误差仍是：

```text
E = 2^-30 + 2^-37 + 2^-39 = 9.404175216332078e-10
2E < 1e-8
```

公式和 `GUARD_D2` 没有改。

## 实际探测

主机和编译探针都通过了本次编写的检查：半 ULP 加法、次正规数乘 1 仍为次正规、最小次正规数除以 2 下溢为 0、`nextafter`、四则运算、`sqrt(2)`、有符号零、大有限值。最小次正规数除以 2 得到 0 记为合法下溢，不记为 FTZ。

这些探针不能代替 MXCSR。本次没有读取 SSE/AVX MXCSR，也没有修改系统浮点控制字。

| 项 | 状态 | 范围 |
|---|---|---|
| IEEE-754 binary64 运算探针 | PASS | 本次 Python、NumPy 和参数传入的 Numba 探针 |
| 次正规数不被输入冲零 | PASS | 上述探针 |
| FTZ / DAZ / MXCSR | UNKNOWN | 未读取目标 SIMD 控制寄存器 |
| 不安全浮点重结合 | 未在已检查内核的 LLVM 文本中看到 `unsafe-fp-math` | 只覆盖本次编译出的签名，不是全部未来编译 |
| 正确舍入的 libm sqrt | UNKNOWN | 探针与 `math.sqrt` 一致，不是 libm 证明 |
| 单线程 | PASS | `numba.get_num_threads()==1`，四个线程变量为 1 |
| 固定依赖和源码 | 已记录 SHA256 | 当前工作区，不是 Git commit |

已检查内核：`_normalize_into`、`_sum_of_squares`、`_finalize_distance`、`_upper_d2_kernel`、`_down_sum_gap_squares`，以及探针 `_compiled_arith`。`_down_ratio_product` 在本版本是普通 Python 函数，没有 LLVM。签名里同时出现了只读和可写的 float64 数组。没有把“字符串没出现”写成充分证明。

## 域内交叉

1000 对 `abs(z) <= 32` 的向量，长度 2、3、17、64、511、512，种子 20261125。`R` 是左到右平方和再除以长度。

| 项 | 实际值 |
|---|---:|
| samples | 1000 |
| violations | 0 |
| nonfinite upper | 0 |
| max abs(real(D²) - R) | 1.5796547989132135e-12 |
| max upper excess | 3.454883773818186e-11 |

`E` 没有用样本最大值拟合。最大误差小于理论 `E`。

## 生命周期

认证范围只到当前进程里、构建和查询仍然看到同一个 `environment_certified()` 前提的这段计算。

- 准备时为假：不剪枝。
- 每次删除前重新读取认证。还没有剪过时认证消失，关闭后续剪枝并完整评分。
- 已经剪过之后认证消失：抛出 `RuntimeError`，不返回 `is_exact=True`，不复用已经失效的删除。
- 结束时再检查一次。这一次不能代替中间检查。
- 构建期间前后两次检查仍同时成立才记录 `built_certified`。

查询只在开始时为真、第一次剪枝门控已经为假的回归：`exact_evaluated=2`，`pruned_node=0`，`pruned_env=0`，`uncertified_fallbacks>=1`，`is_exact=True`。剪枝之后认证消失的回归抛出过期错误。

未认证构建即使查询替身为真，block、envelope、USI 也不剪枝。Pair 没有持久盒子，查询认证为真时可以按自己的门控剪枝，不要求 `built_certified`。

## 资源烟雾

最终全量测试保存的子进程记录：PID 196，退出码 0，耗时 5.41761669999687 秒。采样间隔 0.05 秒，105 次。峰值采样 RSS 4505600 字节。这不是进程生命周期峰值。没有主动分配数 GiB。静态估计没有和这次 RSS 混写。该采样值在 DATA-002 标记为 `RSS_MEASUREMENT_UNVERIFIED`，留到 EXP-001 核对 worker PID 和进程树。
