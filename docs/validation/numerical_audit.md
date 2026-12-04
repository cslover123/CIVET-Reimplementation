# Canonical 距离的条件误差界

记录日期：2026-11-26。这是条件浮点证明和本次 Windows 运行证据。它不是所有进程的环境证书，也不是端到端 No False Dismissals。

## 三条必须分开的陈述

- Mathematical proof：区间 gap 不超过实数段均值之差；pair 与 set 的有理系数公式不超过已存储 float64 向量的实数 `D^2`。测试用 `Fraction.from_float` 比较，不把 `guard_d2` 加进这条不等式。
- Conditional floating-point proof：在下面的前提下，canonical 返回值 `D` 的实数平方与 `R` 的绝对差不超过 `E`。
- Runtime evidence：本次进程的 binary64 探测、Numba 签名和一次 LLVM 文本检查。一次运行不能代表所有编译路径。

`R` 是两条已存储 float64 向量逐项实数差的平方和，再除以长度。`real(D)^2` 是把返回的 float64 距离当成有理数再平方。Oracle 的标准化不进入这项比较。

## 前提

- IEEE-754 binary64，round-to-nearest，渐进下溢。
- 无 FTZ/DAZ，无并行归约，无把多次舍入收成未证明 FMA 后仍超出下述松界的优化。
- `l <= 512`，`abs(z_i) <= 32`。
- 实现顺序与 `distance.py` 一致：减法、平方、从左到右累加、除以长度、`math.sqrt`。
- `fastmath=False`。`sqrt` 按正确舍入。
- 溢出不进入这条界；非有限距离按已有 `NumericalError` 使查询失败。

单位：`u = 2^{-53}`，次正规绝对余量 `delta = 2^{-1074}`。对不溢出的基本运算，采用

`abs(fl(x) - x) <= u*abs(x) + delta`。

正常数范围内 `u*abs(x)` 已经盖住 round-to-nearest 的半个 ULP；`delta` 用来盖住结果落入次正规或下溢时的绝对误差。它比半个次正规 ULP 宽，因此是松的。

## 逐步界

记精确差 `δ`，`|δ| <= 64`。浮点差 `d = fl(δ)`。

减法：`|d-δ| <= 64u + delta = 2^{-47} + 2^{-1074} < 2^{-46}`。

平方：`|d^2 - δ^2| = |d-δ|(|d|+|δ|) <= 2^{-46} * (128 + 2^{-46}) = 2^{-39} + 2^{-92}`。乘法舍入再加 `u * d^2 + delta`。`d^2 < 4096 + 2^{-38}`，所以 `u*d^2 < 2^{-41} + 2^{-52}`。两项相加仍小于 `2^{-38}`。因此每个浮点平方项与精确 `δ^2` 的绝对差小于 `2^{-38}`，并且该浮点平方小于 4097。

累加：`l` 个小于 4097 的项之和小于 `512 * 4097 = 2^{21} + 512 < 2^{22}`。若精确加法输入小于 `2^{22}`，一次舍入的绝对误差小于 `u*2^{22} = 2^{-31}`，再加 `delta` 仍小于 `2^{-30}`。归纳：第 `k` 个浮点和与前 `k` 个浮点平方的实数和相差不超过 `k*2^{-30}`。`k <= 512` 时这个差不超过 `2^{-21}`，浮点和仍小于 `2^{22}`，归纳闭合。除以 `l` 后，累加误差对均值的贡献不超过 `2^{-30}`。平方项误差对均值的贡献不超过 `2^{-38}`。

除法：均值小于 4098。`u*4098 + delta < 2^{-39}`。

开方：输入非负且小于 4098，平方根小于 65。正确舍入的绝对误差小于 `u*65 < 2^{-46}`。设返回值为 `D`，开方前的浮点均值为 `q`，则

`|D^2 - q| = |D - sqrt(q)| * |D + sqrt(q)| < 2^{-46} * 131 < 2^{-38}`。

合并：

```text
E = 2^{-38} + 2^{-30} + 2^{-39} + 2^{-38}
  = 2^{-30} + 2^{-37} + 2^{-39}
  = 9.404175216332078e-10
```

`2E = 1.8808350432664156e-09 < 1e-8 = guard_d2`。余量大约是 5.3 倍，不是把样本最大误差拟合成 guard。`guard_d2` 没有改。

若编译器把 canonical 距离里的 `total + difference * difference` 收成一次 FMA，舍入次数更少，仍落在这个按两次舍入放大的绝对界里面。这个 `E` 只针对 canonical 距离的减法、平方、累加、除法和开方。FMA 少一次舍入不能推广成所有区间算法都安全。`gap_interval`、pair 和 set 下界的向外/向下舍入必须按各自的运算顺序单独保持，并且仍要求 `fastmath=False` 和单线程编译前提。本次 `_down_sum_gap_squares` 的 LLVM 文本没有 `"unsafe-fp-math"="true"`。没有该字符串不是唯一认证依据。Runtime Environment Certification 仍然是 PENDING。

## 剪枝比较

设保留候选的 `upper_d2` 都不小于各自的 `R`，`U` 是这些上界的最大，并且 `guard_d2 >= 2E`。若 `LB^2 > U + guard_d2`，则候选的 canonical `D` 严格大于每个当前保留候选。相等距离不能剪，因为 `CandidateID` 还要比较。堆未满、来源未核对、环境未认证或阈值非有限时不做这步。这只说明一次决策。在该段最初记录时，Flat exact 搜索已实现，USI 尚未实现。后续 SEARCH-002 已实现 USI seed、refinement 和条件节点剪枝逻辑（见下文）；生产剪枝仍关闭。

## 本次运行证据

Python 3.11.9，NumPy 1.26.4，Numba 0.60.0，四个线程变量都是 1。`np.finfo(float64)` 的尾数是 52，`eps = 2^{-52}`，最小正规数是 `2^{-1022}`，最小次正规数是 `2^{-1074}`。`1 + 2^{-53}` 舍入到 `1`。`tiny/2` 仍非零。最小次正规数乘 1 仍是它自己。最小次正规数除以 2 得到 0，这是正确下溢，不用来否定渐进下溢。

`_down_sum_gap_squares` 的 nopython 签名是四个只读 float64 向量，返回 float64。`_rounding_probe` 是两个 float64 返回四个 float64。`fastmath=False`，没有 `parallel`。没有 Python fallback。

1000 组 `|z|<=32` 的 guard 审计里，最大 `abs(real(D)^2-R)` 是 `6.626182303578541e-13`，出现在长度 511、`m=59`。它小于 `E`。这是观测，不是证明。

1006 次 `upper_d2` 检查里严格违反数是 0。1 次 `+inf` 来自 `1e308` 与 `-1e308` 的溢出，不能当作有限阈值。有限上界相对 `R` 的最大超出是 `9.136617359618242e-11`。

## 尚未证明

- 其他机器、其他 Numba 构建或打开了 FTZ/DAZ 的进程。
- `|z| > 32` 或 `l > 512`。
- SAX 无穷端点被截成有限盒子之后仍然覆盖成员。
- 真实索引搜索在所有输入上的 No False Dismissals。已测输入上的条件路径没有发现 false dismissal，这不是全称证明。

因此 `environment_certified()` 返回 false。SEARCH-001 的生产 `exact_search` 在这个返回值下不调用会删除候选的 `can_prune` 成功分支。Block 或 Envelope 的 `domain_ok`、结构合法和内容指纹都不是这次认证。

## SEARCH-001 的门控

生产剪枝路径已经接到 pair、block 和 decoded envelope 下界，但还要同时满足请求、查询时运行环境、Block/Envelope 的构建时认证记录、可信构建、完整性、store 身份、候选覆盖、本次 `prepare_query` 和 `abs(z) <= 32`。当前环境项为 false，所以生产剪枝关闭，查询改为完整 exact fallback。未认证环境构建的盒子不会因为后来的查询替身而变成可剪枝。

`TopK.threshold2` 在 heap 未满时返回 `+inf`，满了以后返回保留候选 `upper_d2` 的最大值。比较仍由 `can_prune` 做一次严格的 `nextafter(U + 1e-8, +inf)`。测试可以通过替换 `environment_certified` 执行这条分支。那些剪枝计数是条件路径结果，不是生产认证，也不是一次 runtime probe 就能外推的结论。

一次运行时探测通过，仍然不是整个进程和全部编译路径的认证。本阶段没有把 `environment_certified()` 改成 true。

SEARCH-002 已经实现 USI 的 best-first 访问和 exact refinement。USI search logic implemented 不等于 Runtime certification completed。节点和 Envelope 下界只有在构建认证、查询认证、可信来源、身份、覆盖、`domain_ok` 和本次 query 准备全部成立时才能删除候选。真实 `environment_certified()` 仍返回 false。未认证构建不能靠查询替身获得剪枝资格。Advisory 优先级可以改变访问顺序，不能删除候选。已测输入的 canonical 一致不是端到端 No False Dismissals 的全称结论。

认证不是只在 `prepare` 时采样一次。每次准备删除候选时，以及 `finish` 时，都会再次调用 `environment_certified()`。开始时为假则不剪枝。已经剪过之后如果认证消失，查询失败，不返回 `is_exact=True`。还没有剪过时，认证消失只关闭后续剪枝并继续完整评分。一次结束检查不能代替这些中间检查。

Canonical 标准化失败仍是 `NumericalError`。若标准化已经成功、只有 UPAA 区间失败，搜索复用那一次 canonical 向量，关闭剪枝，USI 优先级用 0，并完整评分。Block 构建遇到区间失败时仍拒绝整张表，不使用错误的盒子，也不静默丢掉候选。降级成“保留候选但没有盒子”需要单独批准，本阶段不改这个构建契约。

## 标量定义域

`E` 的推导没有改。`gap_interval` 只接受能无损进入 float64 的端点。Python `float` 和 `numpy.float64` 按原值使用。普通整数只有在 float64 能精确表示时才接受。`numpy.float32` 的有限值可以，因为它升到 float64 不丢信息。`2**53+1` 不能精确表示，现在抛出 `ValueError`，不再先变成 `2**53` 再把真实 gap 1 算成接近 2。`bool` 和 `numpy.bool_` 不是端点。

`can_prune` 的标量转换如果溢出、不是有限非负数、或不能无损解释，就当作没有可用阈值，返回 false。`threshold2()` 自己抛出异常时也返回 false。`GUARD_D2` 仍是 `1e-8`。

`gap_interval` 现在还接受非空扩展实数闭区间。正 gap 只在严格分离、并且参与减法的两个内侧端点都有限时出现，然后仍向下舍入。`NaN`、退化无穷和会溢出的减法返回 `0`。这不改变 `E`，也不让 `box_lb2` 接受带无穷端点的 `BoundBox`。

`decoded_box_lb2` 在进入同一个向下求和内核之前检查 `DecodedBox`。合法扩展区间一旦严格分离，参与减法的两个内侧端点都是有限的。平方或累加无法确认时返回 `0`。这不改变 `E`，也不把该函数的正值当成生产剪枝许可。
