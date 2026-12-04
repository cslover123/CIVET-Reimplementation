# 设计决策

> Historical development record (November 2026). Status, plans, and paths are preserved as recorded; not current release instructions. See the [Final Report](../../report/submission/CIVET_report_final.pdf) and [current documentation index](../README.md).

这里只记录 Project Initialization 中已经发生的选择。标成“待确认”的条目还没有人工批准；在批准前不把它当成可以继续扩大实现的授权。数学定义没有改。

## ADR-ENV-001 安装 Python 3.11.9，不改依赖 pin

- 日期：2026-11-26
- 问题：规范要求 Python 3.11。机器上只有 Python 3.14.2 和 3.9.10。
- 备选：改用 3.14 并调整 Numba/NumPy；或安装规范中的 3.11。
- 决定：安装 Python 3.11.9（win_amd64）。直接依赖保持 numpy 1.26.4、numba 0.60.0、scipy 1.13.1、pytest 8.3.3、hypothesis 6.112.0、matplotlib 3.9.2、psutil 6.0.0。
- 理由：规范已经指定版本。换成 3.14 会同时改变语言和二进制兼容范围，属于必须先询问的版本变更。
- 批准：沿用规范中的既有 pin，没有新的版本批准。
- 对实验的影响：当前只建立了 Windows 虚拟环境。WSL2 Ubuntu 存在但未使用，不能把两边的计时放进同一张表。

## ADR-ENV-002 lock 策略

- 日期：2026-11-26
- 问题：规范要求 `pyproject.toml` 声明依赖，并用 `requirements-lock.txt` 记录实际 freeze。
- 决定：直接运行依赖和开发依赖在 `pyproject.toml` 中用 `==` 固定。`requirements-lock.txt` 保存 `pip freeze --exclude civet` 的完整输出，包括传递依赖。本地 editable 包不写入 lock，避免写入这台机器的绝对路径。
- 理由：规范给出的安装命令是先安装固定版本，再 `pip install -e . --no-deps`，最后 freeze。
- 批准：2026-11-26 由 DEC-002 接受当前 `requirements-lock.txt`。不要求本期做哈希锁定。
- 对实验的影响：没有实验。后续安装应使用同一 lock，而不是重新放开传递依赖。

## ADR-ENV-003 Numba 中的 ldexp 原语

- 日期：2026-11-26
- 问题：§7.3 要求缩放使用 `frexp`/`ldexp`，ENV smoke 要求检查 `nextafter` 和 `ldexp`。Numba 0.60.0 对 `np.ldexp(float64, int64)` 报 `TypingError`。
- 备选：升级或降级 Numba；在内核里改用 `math.ldexp`；放弃 Numba。
- 决定：不改版本。smoke 证明 `math.ldexp`、`math.frexp`、`math.nextafter` 和 `np.nextafter` 可编译，并且与解释器结果一致。`np.ldexp` 的编译失败被保留为一条测试。
- 理由：可用原语已经满足 smoke。更换 Numba 属于依赖变更，不能在本阶段自行决定。
- 批准：2026-11-26 由 DEC-003 批准。后续 MATH-001 使用 `math.ldexp`、`math.frexp`、`math.nextafter` 和已验证的 `np.nextafter`。`np.ldexp` 在 Numba 0.60.0 中的编译失败保留为兼容性记录，不把它写成算法性质，也不更换 Numba。
- 对实验的影响：2026-11-26 的 MATH-001 已用这些 `math` 函数实现距离内核。以后的方法仍须共享这一套运算，不能另写一套累加顺序。

## ADR-API-001 本阶段只冻结类型

- 日期：2026-11-26
- 问题：API-001 要求把 §11 的配置和标识变成可测试的接口，同时初始化提示禁止实现算法。
- 决定：公共类型放在 `src/civet/types.py`。导出配置、标识、`SearchStats`、`SearchResult`、`BoundBox`、`QueryCache`、`SeriesRecord` 和 `SeriesStore`。API-001 当时不提供距离、UPAA、索引或检索函数。2026-11-26 起，距离只放在 `civet.distance`，类型模块仍然不导出算法。
- 论文依据：Problem 1（期刊页 2125）给出单一序列、闭长度区间和 Top-K。多序列 `series_id`、0-based 切片和相等距离按标识排序来自规范 §2、§7.1、§7.7，不是新的数学定义。
- 批准：DEC-001 接受当前解释，但 API 仍未最终冻结。PAPER-001 完成后仍需人工复核。
- 对实验的影响：没有检索结果。

## ADR-API-002 待确认的校验选择

这些选择都拒绝非法值，不截断、不改写公式。它们仍需要人工确认，因为规范没有给每一项单独的函数名。

| 选择 | 依据 | 确认前的限制 |
|---|---|---|
| `SearchConfig.method` 只接受 `pair`、`block`、`envelope`、`usi` | §11 把 exhaustive 定为单独 API，索引模式只有这四个 | 不把 `exhaustive` 塞进 `SearchConfig` |
| `max_visit=-1` 拒绝，无限制只用 `None` | §8.4 写明 API 使用 `None` | 调用方不能用 `-1` 表示不限 |
| `SearchStats` 的六类终端去向之和必须等于 `total_candidates` | §7.7、§11.3 | 不强制 `seed_exact_evaluated + refinement_exact_evaluated == exact_evaluated`，因为规范没有写出这个等式 |
| 两个 `IndexConfig` 不相等即 build/query mismatch | §11 要求 mismatch 抛出 `ValueError`，但没有函数名 | 没有新增第二个公共函数 |
| `QueryCache.box` 必须逐分量覆盖各长度的上下界 | §11 中 box 是各长度 UPAA 的外包络 | 这里只检查形状和包含，不计算 UPAA |
| `metadata` 保存为只读映射 | `SeriesStore` 被规定为不可变 | 字段语义仍是调用方传入的字典副本 |
| 候选长度限制为 2 到 512 | §7.1 的项目安全上限 | 没有放宽论文没有写出的 512 |

DEC-001 已经接受其中的 method 取值、`max_visit` 语义、非法配置报错，以及 frozen dataclass 和只读 metadata。表中其余行仍是当前实现，最终 API 冻结仍等待 PAPER-001 之后的人工复核。复核前不另起一套类型，也不修改 `types.py`。

## Human-approved Decisions

以下三项由项目负责人于 2026-11-26 批准。它们不修改论文公式，也不把 API 标记为最终冻结。

### DEC-001 Public API Interpretation

接受当前公共接口解释：

- `SearchConfig.method` 仅允许 `pair`、`block`、`envelope`、`usi`。Exhaustive baseline 使用独立 API。
- `max_visit=None` 表示无限制。`max_visit=-1` 非法并抛出 `ValueError`。`max_visit=0` 合法，表示跳过近似种子、直接精确 refinement。
- 非法配置抛出 `ValueError`。
- Frozen dataclass、只读 metadata，以及 `mappingproxy` 默认值的构造修复均被接受。

API-001 仍是 Implemented and Tested, Pending Review。本次没有修改 `src/civet/types.py`。

### DEC-002 Dependency Lock

接受当前 `requirements-lock.txt` 作为 Windows / Python 3.11 开发环境的版本锁定。本期不做完整哈希锁定。不升级、降级、重建虚拟环境，也不新增第三方库。2026-11-26 复核时，lock 与 `pip freeze --exclude civet` 逐行相同。`pillow==13.0.0` 和 `python-dateutil==4.0.0` 已安装，并且 `pip show` 显示它们的 `Required-by` 是 matplotlib 3.9.2。

### DEC-003 Numba Numerical Compatibility

批准后续 MATH-001 使用 `math.ldexp`、`math.frexp`、`math.nextafter` 和已验证的 `np.nextafter`，用来替代 Numba 0.60.0 不能编译的 `np.ldexp`。不更换 Numba。保持 `fastmath=False`、单线程和 float64。`np.ldexp` 的 `TypingError` 是该版本的编译兼容事实，不是 CIVET 的数学性质。本次不实现这些数学函数。

## PAPER-001 新记录的歧义

这些是本次读论文后的观察。规范 §5.4 已有 A01–A11 的项目决定；这里不另造冲突编号，也不把未批准的新方案标成 approved。

| 标签 | 观察 | 状态 |
|---|---|---|
| A04 再确认 | Algorithm 1 正文写 descending，伪代码注释写 Min-heap，第 6 行用 `>=`。Algorithm 2 第 4 行写 `bsf`，形参是 `KThBsf`。 | 继续使用规范已有决定：min-heap，剪枝用严格 `>`，`bsf` 视为 `KThBsf`。 |
| A-env-window | Definition 10 正文写 sliding window，公式是 `(i-1)*ws < j <= min(n, i*ws)`，分组不重叠。 | 按公式实现不重叠分组。正文用词不单独改公式。 |
| A-thm3-domain | Theorem 3 证明写 `0 < lmin < \|S\|`。等号 `\lvert S\rvert = lmin` 时，单调性给出的是 `<=`，不是严格 `<`。 | 记录措辞问题。下界方向在等号处仍然成立。不改公式。 |
| A03 再确认 | Eq. 6–9 的文本层经常不带帽；Theorem 3 的结论是 `D_usn`。Eq. 14 已在 PDF 第 6 页看到帽子。 | 继续使用规范 A03：索引特征来自标准化后的序列。原始 ED 下界不能直接剪标准化距离。 |

## ADR-MATH-001 在未冻结接口上实现距离

- 日期：2026-11-26
- 问题：PAPER-001 仍是 `AUDIT_COMPLETED_PENDING_HUMAN_REVIEW`，API-001 仍是 `IMPLEMENTED_AND_TESTED_PENDING_REVIEW`，API Freeze 仍是 `NOT_FROZEN`。距离实现依赖这些暂定类型。
- 决定：MATH-001 可以作为有限依赖例外，在当前类型上实现、测试并准备审查。这不表示 PAPER-001 或 API-001 已经通过全部验收，也没有第二位成员签字。
- 范围：算法代码只增加 `src/civet/distance.py` 和 `tests/test_distance.py`。同步更新了数学、决策、进度、来源和贡献记录，并把包说明改成指向 `civet.distance`。不改 `types.py`、依赖版本、`guard_d2` 或规范公式。不实现 UPAA、oracle、baseline、block、envelope、USI 或检索。
- 批准：这是本次任务指令中的范围例外，不是新增的人工签名。

## Change Proposals

### CP-001 只读数组标志可以被重新打开

决定：Deferred with required safeguards。2026-11-26 在 NumPy 1.26.4 上，拥有自身数据的数组执行 `setflags(write=False)` 之后，再次 `setflags(write=True)` 成功。因此只读标志不是绝对不可变性。

本次不修改 `types.py`。MATH-001 的距离函数不改输入数组，也不改调用者的 `writeable` 标志。`prepare_scaled` 把新数组标成不可写，但这只是接口边界，不能阻止后续 `setflags`。

DATA-001 在正式建索引前必须核实：`SeriesStore` 是否拥有独立缓冲区，外部修改是否会改变已存储数据，索引使用期间数据是否保持稳定，以及是否需要复制或采用规范允许的其他所有权方案。当前不要求抵御恶意调用 `setflags` 的调用者。2026-11-26 的 ADR-DATA-001 已对 `SeriesRecord` 执行 bytes 快照；上面的“不修改 types.py”只描述当时的 MATH-001 范围。

### CP-002 metadata 只是浅层只读

决定：Deferred, non-blocking。接受当前顶层 `mappingproxy`。不宣称嵌套 metadata 已经深度不可变。DATA-001 需要保证 manifest 和 dataset identity 的稳定性。本次不修改 metadata 实现，也不阻塞距离。2026-11-26 的 ADR-DATA-001 已补上顶层快照；嵌套对象仍然不深度冻结。

### CP-003 检索计数的统计语义

决定：Statistical semantics approved; implementation deferred。成功完成的精确检索使用：

- `total_candidates = exact_evaluated + pruned_candidates`
- `exact_evaluated = seed_exact_evaluated + refinement_exact_evaluated`
- `pruned_candidates = pruned_pair + pruned_block + pruned_env + pruned_node + pruned_start`

每个候选的终态互斥。没有 seed 阶段的方法，包括 exhaustive 和 flat envelope search，使用 `seed_exact_evaluated = 0`，并且 `refinement_exact_evaluated = exact_evaluated`。`bound_calls` 不是候选数量。为 `upper_d2` 多做的计算不重复增加 `exact_evaluated`。异常、超时或尚未完成的查询不能假装满足这组等式。

本次只记录定义，不实现 `SearchStats` 的新逻辑，也不实现搜索。DATA-001 没有修改 `SearchStats`。

## ADR-DATA-001 序列快照、metadata 快照和 manifest 约定

- 日期：2026-11-26
- 来源：本次项目技术指导。没有新增组员签字。
- 决定：在暂定 API 上实现 DATA-001。这不表示 API 已冻结，也不表示 PAPER-001、API-001 或 MATH-001 已完成人工复核。

### CP-001 执行

`SeriesRecord` 现在把已通过检查的 float64 向量用一次 `tobytes(order="C")` 放进不可变 `bytes`，再由 `np.frombuffer` 提供只读视图。公共构造函数没有变。调用者的数组和 `writeable` 标志不改。实测 `OWNDATA` 为 False，因为生命周期由这份 `bytes` 持有，不表示仍然别名到输入。`setflags(write=True)` 在当前 NumPy 1.26.4 上抛出 `ValueError`。`get_slice` 返回该视图的只读切片，并与记录共享内存。

DATA-001 当时的 `_lock_f64` 仍给 `BoundBox` 和 `QueryCache` 做普通复制。那些数组当时仍可能被 `setflags(write=True)` 重新打开。原有测试没有把 `OWNDATA=True` 写成 `SeriesRecord` 的必要条件，所以没有删除测试。UPAA-001 已把这两类对象改成下面的 bytes 快照。

这不防御通过 `ctypes` 改写内存的调用者。

### CP-002 执行

`SeriesRecord` 对 `dict` 和 `MappingProxyType` 都执行 `MappingProxyType(dict(self.metadata))`。之后修改原字典的顶层键不会改变记录。顶层赋值仍然失败。嵌套 list 或 dict 仍与调用者共享，不宣称深度不可变。索引身份使用 manifest 和已验证的数据内容，不使用 metadata 对象地址。

### 路径和 processed_sha256

相对路径、文件 SHA256 和聚合 `processed_sha256` 的定义写在 `docs/data_manifest.md`。聚合哈希是项目工程设计：对 `[[series_id, n, file_sha256], ...]` 做无空格 ASCII JSON 后再 SHA256。它不是论文公式，也不是 `.npy` 字节串联。`raw_sha256` 是必需字段，值可以是 null 或 64 位小写十六进制，本阶段不打开原始下载。完整 manifest 文件哈希与 `processed_sha256` 语义不同，索引核对留给以后的 INDEX 任务。

## ADR-BASELINE-001 独立 Oracle 与数据层遗留问题

- 日期：2026-11-26
- 来源：本次项目技术指导。没有新增组员签字。
- 决定：在暂定 API 上实现 BASELINE-001。Oracle 使用 `divmod` 整数 ceiling、`Fraction` 矩和局部 `Decimal` 开方，按长度优先枚举候选，并用自己的 float 距离做 `Match.key` 排序。它不调用 `civet.distance` 或 `civet.data`。这不表示 API 已冻结。

### Issue A — ndarray 属性仍可修改

`SeriesRecord.values` 的底层 `bytes` 不可变，但 ndarray 的 `shape`、`dtype` 等属性仍可能被改写。后续算法不得修改 `shape`、`dtype`、`strides`、`writeable` 或数据缓冲区。索引构建前还要再检查结构和身份。UPAA-001 把 `BoundBox` 和 `QueryCache` 的数值缓冲也改成 bytes 快照；ndarray 元数据仍可被改写，Issue A 继续保留。当前对象没有绝对不可变性，也不防御 `ctypes`。

### Issue B — `data/processed` 目录符号链接

`_processed_file` 会 `resolve` `data/processed` 作为允许根。若该目录本身是指向项目外的符号链接或 junction，解析后的文件会落在外部根之内，现有检查可能放行。外部审查已经复现。本次只记录，不改 `data.py`。DATA-002/003 正式管线之前要做最小修复：确认解析后的 `data/processed` 仍在实际项目根之下，并补上目录符号链接或 Windows junction 的回归测试。此前因 `WinError 1314` 跳过的文件符号链接测试没有通过。

### 近并列排序

常量查询 `[0,0]` 对 `[0,0,1]` 和 `[0,1,2]` 的实数距离都是 1。当前 Windows 环境里 Oracle 两个距离都是 `1.0`，canonical 距离分别是 `1.0` 和 `0.9999999999999999`。因此 Oracle Top-1 是 series 10，canonical Top-1 是 series 25。这是 float64 最终舍入，不是候选遗漏。生产距离没有为了消除这一差异而修改。`guard_d2` 没有改。

Oracle 的距离上下文把 `Decimal` 精度限制在 200 位。这足够做小样本诊断，不是任意精度证书，也不能当作剪枝证明。

## ADR-BASELINE-002 优化穷举的工程契约

- 日期：2026-11-26
- 来源：本次项目技术指导。没有新增组员签字。
- 决定：在暂定 API 上实现 BASELINE-002。这不表示 API 已冻结，也不表示此前任务已经完成人工复核。

### scan_tile

规范 §11.1 写出 `scan_tile(values, qcache, coords, k)`，但没有规定具体返回结构。仓库里原先也没有另一个 `scan_tile`。本次不另起第二套公共类型，采用下面的暂定工程签名。它不是论文公式。

```python
def scan_tile(values, qcache, coords, k) -> tuple[tuple[tuple[float, int, int], ...], int, int]:
    ...
```

`values` 是一条序列。`qcache` 是 `prepare_scaled` 的逐长度标准化查询，不是 UPAA `QueryCache`。`coords` 的形状是 `(B, 2)`，dtype int64，每一行是唯一的 `(start, length)`。返回值是按 `(distance, start, length)` 升序的局部结果、`exact_evaluated` 和 `local_heap_updates`。同一个 tile 的 `series_id` 固定，全局合并时再写回。非法坐标在进入 Numba 之前抛出 `ValueError`。

### Tile、内核和 heap

Tile 容量是私有常量 4096，不是 `exhaustive_search` 的参数。坐标缓冲、长度 `hi` 的 scratch 和局部 heap 都按这个容量或 `min(k, 容量)` 复用，不物化全部候选。正式扫描在 `@njit(fastmath=False, cache=False)` 内核中完成，不使用 `parallel` 或 `prange`。

局部键是 `(distance, start, length)`。全局键是 `(distance, series_id, start, length)`。全局 heap 保存取负后的 Python int，因此 `series_id = -2**63` 不会在 int64 里溢出。距离使用 canonical `D`，不用 `D²`。

一个候选如果不在本 tile 的前 `min(k, C_tile)` 名里，那么该 tile 里已经有这么多个更优的完整键，它不可能进入全局 Top-K。这个结论依赖 tile 不重叠、每个候选都被精确评分，以及两边使用同一全序。Heap 淘汰不是剪枝。

### heap_updates

`SearchStats.heap_updates` 是局部 heap 的 push 或 replace 次数加上全局 heap 的 push 或 replace 次数。同一个候选可以两边各计一次，所以不要求 `heap_updates <= exact_evaluated`。以后的 SEARCH 任务沿用这个操作口径，避免统计定义漂移。不新增 `SearchStats` 字段。

### 共享距离收尾

`_finalize_distance` 只把已有的平方和变成 `sqrt(sum / length)`，并在非有限时返回 NaN。`distance_from_z` 和 `distance_ed` 仍通过原来的 Python 边界抛出 `NumericalError`。缩放和标准化算法没有改。重构前后 10 组固定输入的 `float.hex()` 逐位相同。

## ADR-UPAA-002 向下平方下界和 fail-closed 剪枝

- 日期：2026-11-26
- 来源：本次项目技术指导。没有新增组员签字。
- 决定：在暂定 API 上实现 `gap_interval`、`pair_lb2`、`box_lb2`、`can_prune`。这不表示 API 已冻结。`types.py` 中的 Frozen 只说明 dataclass 契约，不是最终冻结。

结构合法的 `BoundBox` 或 `QueryCache` 只保证形状、有限端点和 box 覆盖矩阵。它可以装入错误特征。下界函数不把类型本身当成数学来源。未来 SEARCH 只能使用内部构造并核对过的表示。来源、成员覆盖或 `environment_certified()` 任一不成立时，`certified` 必须为 false，不能因为对象类型合法就剪枝。不新增 `QueryCache` 字段。

`GUARD_D2 = 1e-8` 只定义在 `civet.bounds`。距离模块不另写一个数值。guard 只在 `can_prune` 里加一次：`nextafter(threshold2() + GUARD_D2, +inf)`，比较使用严格大于。

Heap protocol 是工程接口，不是论文公式。`threshold2()` 在未满时为 `+inf`；满时是当前保留候选的最大 `upper_d2`，不是第 K 名单独的 `upper_d2`，也不是 `D*D`。本次测试替身用扫描求最大，不实现 O(1) 缓存。真实 `TopK.offer` 留到 SEARCH-001。`environment_certified()` 当前恒为 false。生产路径没有调用 `can_prune`。

### SAX 无穷端点

当前 `BoundBox` 拒绝非有限端点。以后的 SAX breakpoint 表可以包含真实 `-inf` 和 `+inf`。那些端点不能直接传给现在的 `BoundBox`，也不能换成未经证明的有限数字。若用 `|z|<=32` 把解码盒子截到 `[-32, 32]`，必须证明真实成员仍被覆盖；若还要盖住 outward feature 端点，必须另证这个更强不变量。不能证明时关闭该索引的全部剪枝。本次非有限 gap 返回 `0.0`，倒置区间抛出 `ValueError`。`+inf` 下界不能触发 `can_prune`。

### 条件误差界

`docs/numerical_audit.md` 给出 `E = 2^{-30} + 2^{-37} + 2^{-39}`。在列出的 IEEE-754 前提下 `2E < guard_d2`。本次 Windows 探测与 LLVM `fastmath=False` 证据不能推广到所有进程。因此：

```text
Conditional Floating-Point Proof = ESTABLISHED
Runtime Environment Certification = PENDING
Production Certified Pruning = NOT_INTEGRATED
```

单次合法剪枝决策的安全性只在测试替身的明确前提下检查过。端到端 No False Dismissals 没有证明。

## ADR-UPAA-001 均匀分段、保守区间和缓存所有权

- 日期：2026-11-26
- 来源：本次项目技术指导。没有新增组员签字。
- 决定：在暂定 API 上实现 UPAA-001。这不表示 API 已冻结，也不表示此前任务已经完成人工复核。不实现 `pair_lb2`、`box_lb2`、`gap_interval`、`can_prune`、Block、SAX、Envelope 或 USI。

### 分段和区间

`segment_edges`、`upaa`、`upaa_interval`、`prepare_query` 放在 `src/civet/upaa.py`。边界是整数 `(j * l) // m`。点均值从左到右累加。区间对每次加法和最后的除法使用 `math.nextafter` 向外舍入。单元素段和常量段使用精确 `[v, v]`。非有限结果抛出 `NumericalError`。`prepare_query` 只调用一次 `prepare_scaled`，保留闭区间中的每个长度，再用逐维 min/max 形成 query box。`|z| > 32` 不截断，也不能当作剪枝证书。

内核是 `@njit(fastmath=False, cache=False)`，没有 `parallel` 或 `prange`。当前 Numba 0.60.0 已编译 `_upaa_into` 和 `_upaa_interval_into`，没有 Python fallback。

### CP-001 执行（BoundBox 与 QueryCache）

`_lock_f64` 现在用 `tobytes(order="C")` 和 `np.frombuffer` 保存一维或二维 float64。一维结果直接使用该缓冲，二维结果再 `reshape`。普通 `setflags(write=True)` 失败。调用者的数组和标志不改。`QueryCache` 用 `BoundBox(lower, upper)` 再做一份 box 快照，并重新检查覆盖关系，因此 `cache.box is not original_box`。不为每个候选复制 query cache。

bytes 缓冲不阻止改写 ndarray 的 shape、dtype 或 strides。Issue A 保留。索引阶段不得把外部构造的无效 `QueryCache` 当作 certified pruning 依据。

### Lazy tile

`baseline._tile_spans` 改为生成器，容量仍是 4096，区间内容和顺序不变。`exhaustive_search` 与 `scan_tile` 的公共签名不变。公开 `scan_tile` 仍不强制 `B <= 4096`。这只减少一次性保存全部区间列表的内存，不改变 Top-K 或 `SearchStats`。

## ADR-INDEX-001 Block 网格、流式构建和来源字段

- 日期：2026-11-26
- 来源：本次项目技术指导。没有新增组员签字。
- 决定：在暂定 API 上实现 `build_blocks` 和 `iter_block_ids`。这不表示 API 已冻结，也不表示此前任务已经完成人工复核。不实现 SAX、Envelope、USI 或正式 search。

### 网格

0-based 半开网格按 Definition 9 取角点，再裁剪到合法候选。证明见 `docs/math.md` 第 25 节。非空 Block 的最短成员长度就是 `length0`。空 Block 不保存。非空个数公式是工程计数，用来一次分配数组，不是论文新公式。

构建器对每个合法窗口调用已有的 `_normalize_into` 和 `_upaa_interval_into`，只保留该 Block 的端点 min/max。它不复现 ULISSE 的批量构建优化，也不把论文的 `O(M^2 N m / W)` 记成已经达到。持久数值数组是 `refs/counts/lower/upper`。临时空间是一个长度 `hi` 的向量和四个长度 `m` 的向量。

### 身份和认证

`build_blocks(store, cfg)` 没有 manifest 路径。`BlockTable.content_fingerprint` 按 series id 顺序，对 `int64` id、`uint64` 长度、ASCII `float64` 和该条序列的 C-order bytes 做流式 SHA256。它是 store content fingerprint，不是原始 manifest hash，也不使用 `id(store)`。`iter_block_ids` 不重新计算它。正式 index 与 manifest 的核对留到集成阶段。

`domain_ok` 只表示构建时观察到的 canonical `z` 是否都满足 `abs(z) <= 32`。`certified` 必须是 false。调用者不能把它改成 true 来表示运行环境已认证。`|z| > 32` 时保留有限表示，但不因此允许生产剪枝。规范化或区间失败则整个 build 抛出 `NumericalError`，不返回部分表，也不填零盒子。

未来 SEARCH 的有效认证至少同时依赖用户配置、runtime environment certification、可信 query、可信 index 来源、合法候选覆盖和数值域。当前四项仍是：

```text
Runtime Environment Certification = PENDING
Production Certified Pruning = NOT_INTEGRATED
End-to-End No False Dismissals = NOT_PROVED
Human Review = PENDING
API Freeze = NOT_FROZEN
```

### UPAA-002 审查遗留

`gap_interval` 不再把不能精确落入 float64 的整数先转换成 float 再做减法。`2**53+1` 现在抛出 `ValueError`。`can_prune` 在标量转换溢出或无法无损解释时返回 false，不再泄漏 `OverflowError`。`pair_lb2` 和 `box_lb2` 在进入 Numba 之前检查两端都是有限、有序、C-contiguous 的 float64 向量，并检查 QueryCache 的必要维度。这些检查不重新计算 UPAA。`GUARD_D2` 和 `E` 没有改。结构合法仍然不是数学认证。

## ADR-INDEX-002 SAX、iSAX 前缀和 invSAX

- 日期：2026-11-26
- 来源：本次项目技术指导。没有新增组员签字。
- 决定：在暂定 API 上实现 `make_breakpoints`、`encode`、`decode_prefix` 和 `invsax_key`。这不表示 API 已冻结，也不表示 INDEX-001 已完成人工复核。不实现 Envelope 或 USI。

### 前序入口

`build_blocks` 在计数和标准化之前拒绝 dtype、shape、连续性、只读标志或有限性已被破坏的 `SeriesRecord`。不把 int64 静默转成 float64。分配前用 Python int 估计 `P=B*(32+16*m)` 以及 `2*P`、scratch 和原始数据。达到 4 GiB 软限制就抛出 `MemoryBudgetExceeded`。这不是完整 RSS 监督，不保证 RSS 小于 6 GiB。

指纹改为 `memoryview.cast("B")`。本机 little-endian 上它和原来的 `tobytes` 一致。它仍不是 manifest hash。畸形 mapping ref 抛出 `ValueError`，不泄漏 `KeyError`。

模拟 Block 剪枝的参考排序改为独立的 `canonical_full_sort`。测试循环用局部计数决定样本量，`DIAG` 只报告。`box_lb2` 的求和内核是 `O(m)`；公开包装器还要检查 query 向量。这些检查保留。

### 符号表示

断点来自当前 SciPy 的 `norm.ppf`，外端点是真正的 `±inf`。编码左闭右开。`decode_prefix` 的 `symbol` 是 `depth` 位前缀，不是完整 code。key 用 Python int 做 MSB-first 交错，再写成固定宽度 big-endian bytes。不足 8 的倍数时高位补 0。invSAX 只排序，不剪枝。

`gap_interval` 增加非空扩展实数区间。正差值只在两个内侧端点都有限时向下舍入。`pair_lb2` 和 `box_lb2` 仍只接受有限 `BoundBox`。

### CP-004 解码盒与 BoundBox

Envelope 和 Node 需要覆盖真正的无穷端点。现有 `BoundBox` 拒绝非有限值。不能把 `±inf` 换成 `-32/32` 或其他有限数后再放进 `box_lb2`。

INDEX-003 采用的暂定做法是新增 `DecodedBox` 和 `decoded_box_lb2`，并让 `envelope_box` 返回 `DecodedBox`。原规范写的返回类型仍是 `BoundBox`。规范文件没有改，API 也没有冻结。`pair_lb2` 和 `box_lb2` 继续只接受有限盒子。

## ADR-INDEX-003 紧凑 Envelope

- 日期：2026-11-27
- 来源：本次项目技术指导。没有新增组员签字。
- 决定：按 invSAX key 和有符号 Block ref 稳定排序，再按 Equation 13 做不重叠分组。尾组保留。Envelope 保存真实 counts、最小 `length0` 和 SAX codes，不保留浮点 Block 盒。断点表和它的 SHA256 存在 EnvelopeTable 上。`certified` 仍是 false。

稳定排序的依据：输入 refs 已经严格递增，Python `sorted` 对 key 稳定，因此相同 key 保持 ref 顺序。测试用独立的字符串 bit-plane 和完整元组排序对照。

`sequential_env_ids` 按组内最小完整 ref 排序。它不是数组行顺序，也不是磁盘 I/O 顺序。

`build_envelopes` 不接收 store。结构检查通过不等于候选覆盖或浮点盒已经被证明。内容指纹沿用 BlockTable，不是 manifest hash。

已知数组和 Python 排序对象的估计达到 4 GiB 时拒绝构建。这不是 RSS 认证。

## ADR-SEARCH-001 Flat exact Top-K

- 日期：2026-11-27
- 来源：本次项目技术指导。没有新增组员签字。
- 决定：在暂定 API 上实现 `TopK`、`build_flat_index` 和 `exact_search`。这不表示 API 已冻结，也不表示 INDEX-001、INDEX-002 或 INDEX-003 已完成人工复核。不实现 USI，不实现 Algorithm 2。

### 表示

`pair` 不构建 Block 或 Envelope。`block` 保留有限 `BlockTable`。`envelope` 构建后不保留浮点 Block 表。`FlatIndex` 只能由 `build_flat_index` 创建。内容指纹、表类型或外部重算的校验和都不能单独打开剪枝。

没有 manifest 来源，就不记录 manifest hash。`integrity` 绑定这次构建的配置、指纹、数组字节和 `max_abs_z`。它发现普通改写，不是对抗进程内篡改的签名。

结构、配置或 store 不匹配时拒绝搜索。结构合法但不是可信构建的表也拒绝，不用它的 refs 或 counts 定义候选全集。错误 SAX code 即使指纹和断点 SHA 保持不变，也不能进入 `exact_search`。

### 剪枝

`environment_certified()` 继续返回 false。生产路径因此精确评分全部候选。用户请求认证但环境不满足时，`uncertified_fallbacks` 记一次查询级事件。用户关闭 `certified_pruning` 不计。

测试可以替换认证函数来执行真实的 pair、block 和 envelope 下界分支。该结果标记为条件路径，不写成生产实验。`GUARD_D2` 和 `E` 没有改。`threshold2` 是全部保留上界的最大值。heap 未满时不剪枝。

`max_visit` 不限制 flat exact。`method="usi"` 和 `enhanced_filter=True` 明确拒绝。

### 优化状态

未认证的精确评分复用 BASELINE-002 的 tile 内核。认证开启时的 pair 控制循环是 Python 正确性版本。全局接受的候选会再规范化一次以计算 `upper_d2`，这次不计入 `exact_evaluated`。`Optimization Status = PENDING`。

### Envelope 结构审计

`_audit_table` 现在要求 `E = ceil(B / ws)`，并且第 `e` 组的 offset 正好是 `[e*ws, min((e+1)*ws, B)]`。先检查 offset 落在 `[0, B]`，再读取行。`B=0` 只允许 `E=0` 和 `offsets=[0]`。`sequential_env_ids` 必须等于按每组最小完整 ref 排序的结果，不能只是某个排列。非法结构抛出 `ValueError`。

工作集估计额外计入排序整数、最小 ref 元组、唯一性集合和分组临时列表的 `sys.getsizeof` 样本。这仍不是 RSS。

## ADR-INDEX-004 静态 USI 和 flat 完整性

- 日期：2026-11-27
- 来源：本次项目技术指导。没有新增组员签字。
- 决定：先修复 SEARCH-001 的 dtype 误剪和构建/查询认证门控，再实现静态 iSAX 前缀树。不实现 SEARCH-002，不把 `method="usi"` 改成 envelope 搜索。

### dtype 和构建认证

本地复现：两段长度 4 的序列，query 等于第二段，Block 索引把 `lower` 和 `upper` 的 dtype 改成 int64 且不改字节、不重算摘要。`verify_flat_index` 当时接受了这张表。`certified_pruning=False` 仍返回 series 2、距离 0。认证替身打开后返回 series 1、距离 1.0，`exact_evaluated=1`，`pruned_block=1`，`is_exact=True`。

修复后，摘要绑定字段名、`dtype.str`、秩、shape、布局和分块 memoryview 字节。进入内核前复用 `_require_block_arrays`。错误 dtype 在 `certified_pruning` 为 true 或 false 时都抛出 `ValueError`。重算错误表示的摘要仍然被结构检查拒绝。

`built_certified` 记录构建时 `environment_certified()` 的返回值，并进入摘要。Block 和 Envelope 必须同时具备构建记录和查询时认证。Pair 仍只看查询和候选 `z`。当前真实函数仍返回 false。没有 `force_certified` 开关。

### 树

`node_box` 返回 `DecodedBox`，不改规范文件。分裂启发式是“最多不同 lower symbol，其次更均衡，最后最小维度”。这不是论文作者唯一的规则。相同 lower code 允许 overflow 叶。上界前缀来自后代 upper code 的最大值。Equation 22 使用全局 `lo`。树的 `certified` 保持 false。

空根计入 sentinel，不计入非空叶或内部节点。非根内部节点有两个孩子，root 可以只有一个孩子，因此本实现 `V=O(E)`。没有 unary 节点。

## ADR-INDEX-004 静态 USI 和 flat 完整性

- 日期：2026-11-27
- 来源：本次项目技术指导。没有新增组员签字。
- 决定：先修复 SEARCH-001 的 dtype 误剪和构建/查询认证门控，再实现静态 iSAX 前缀树。不实现 SEARCH-002，不把 `method="usi"` 改成 envelope 搜索。

### dtype 和构建认证

本地复现：两段长度 4 的序列，query 等于第二段，Block 索引把 `lower` 和 `upper` 的 dtype 改成 int64 且不改字节、不重算摘要。`verify_flat_index` 当时接受了这张表。`certified_pruning=False` 仍返回 series 2、距离 0。认证替身打开后返回 series 1、距离 1.0，`exact_evaluated=1`，`pruned_block=1`，`is_exact=True`。

修复后，摘要绑定字段名、`dtype.str`、秩、shape、布局和分块 memoryview 字节。进入内核前复用 `_require_block_arrays`。错误 dtype 在 `certified_pruning` 为 true 或 false 时都抛出 `ValueError`。重算错误表示的摘要仍然被结构检查拒绝。

`built_certified` 记录构建时 `environment_certified()` 的返回值，并进入摘要。Block 和 Envelope 必须同时具备构建记录和查询时认证。Pair 仍只看查询和候选 `z`。当前真实函数仍返回 false。没有 `force_certified` 开关。

### 树

`node_box` 返回 `DecodedBox`，不改规范文件。分裂启发式是“最多不同 lower symbol，其次更均衡，最后最小维度”。这不是论文作者唯一的规则。相同 lower code 允许 overflow 叶。上界前缀来自后代 upper code 的最大值。Equation 22 使用全局 `lo`。树的 `certified` 保持 false。

空根计入 sentinel，不计入非空叶或内部节点。非根内部节点有两个孩子，root 可以只有一个孩子，因此本实现 `V=O(E)`。没有 unary 节点。


## ADR-SEARCH-002 Best-first seed 和 exact refinement

- 日期：2026-11-27
- 来源：本次项目技术指导。没有新增组员签字。
- 决定：先把 Envelope 的实际数组绑进 USI 完整性，并让构建认证覆盖构建前后两次环境检查。然后实现可信 `USIIndex`、min-heap seed 和 exact refinement。不实现 Algorithm 2，不开启生产认证。

### 完整性

本地复现：同一配置的两张手工表，指纹和断点 SHA 相同、code 不同。把树的 `envs` 换成另一张表后，`node_box` 返回 `lower=[-inf, 0]`、`upper=[0, +inf]`，`node_lb2` 返回 `0.6666666666666661`，`verify_usi` 才拒绝。把 `lower_codes.dtype` 改成 `bool_` 时，`node_box` 同样接受。修复后这些公开入口在解码前拒绝。摘要不一致不能靠 `_sound` 跳过。

共同位压缩后，root child 的深度可以大于 1。审计只要求它仍属于原来的首位 routing key。

### 搜索

Frontier 是 `(lb2_or_priority, node_id)` 的最小堆。Root 的 0 不记 `bound_calls`。`max_visit` 只限制展开的非空叶。未认证环境可以用 Equation 22 排序，但不能删除候选，因此 USI 的 `bound_calls` 可以非零。认证剪枝仍走已有的严格 `can_prune`。不实现 frontier 全局提前返回。

`built_certified` 必须在数值构建开始前和结束后都看到 `environment_certified()` 为真。真实函数仍返回 false。

## ADR-TEST-001 认证生命周期和功能冻结候选

- 日期：2026-11-28
- 来源：本次正确性审计。没有新增组员签字。
- 决定：查询不能只在准备时读取一次认证。每次准备删除候选时，以及结束时，都重新读取 `environment_certified()`。已经发生剪枝后认证消失，则整个查询失败。还没有剪枝时认证消失，则关闭后续剪枝并完整评分。

Canonical 失败继续抛出 `NumericalError`。只有 UPAA 区间失败时，复用已经得到的 canonical 向量并关闭剪枝。Block 构建仍在区间失败时拒绝整张表，不改数学契约。

`data/processed` 目录本身的 junction 或符号链接不能把允许根解析到项目外。

复杂度文档区分 `V_push` 和 `V_pop`。`visited_nodes` 仍是弹出次数。不新增 `SearchStats` 字段。

功能冻结候选是 `FUNCTIONAL_NO_PRUNING`，功能目标是 `USI_STATIC_ED`。运行认证保持 PENDING。不把 `environment_certified()` 改成 true。

## ADR-DATA-002 本地合成数据

- 日期：2026-11-28
- 来源：规范 §6.1 和 §15。没有新增组员签字。
- 决定：SYN 用本地 PCG64 标准正态增量的累积和生成，规模只到 N=5000、20000、50000。不取得、也不冒充论文原始二进制。相同 seed 的不同长度是同一条序列的前缀。provenance 里没有真实下载的字段保持 null。空 store 用空 series 列表。AR(1) helper 只做确定性回归，不运行 EXT-001。

TEST-001 功能审计保持通过。processed 目录越界已在 TEST-001 拒绝 junction。运行认证仍未完成，生产剪枝仍关闭。上一阶段 RSS 采样值 4505600 字节标记为 `RSS_MEASUREMENT_UNVERIFIED`，留到 EXP-001 核对 worker PID 和进程树。本阶段不扩展资源监控。

## ADR-DATA-003 真实数据前缀和拆段

- 日期：2026-11-28
- 来源：规范 §6.1、§15.1 和 §15.2。没有新增组员签字。
- 决定：真实数据使用 UCI Individual Household Electric Power Consumption，dataset id 是 `gap_uci`。只取 `Global_active_power`，单位 kW。按源文件顺序保留本地时间字符串 `%d/%m/%Y %H:%M:%S`，不附加时区，也不做夏令时转换。

缺失值、`?`、空字符串、NaN 和 Inf 都结束当前片段，并且不写入该值。非法日期、非法数字和列数不符也结束当前片段。重复或倒序时间戳拒绝该行并结束当前片段；之后只接受严格更晚的时间。相邻已接受时间不是正好 60 秒时，另起片段。不做填充、插值、跨片段拼接或全局 z-normalization。长度为 1 的片段保留。空片段不保存。

`split_count` 只计算选择该前缀时，由缺失、非法行、重复、倒序或非 60 秒间隔造成的片段关闭次数。截断到 `max_points` 和文件结束不算。`missing_rows` 不包含 `timestamp_gap_events`。

发布 N=5000、20000、50000 三个独立 store。较小前缀可以截断最后一个片段。统计只覆盖为了得到这些有效点而扫描到的行，不写成完整 2,075,259 行数据集的统计。`raw_sha256` 是本机计算的压缩包 SHA256。这次下载没有发布者 checksum，不把本机哈希写成官方校验结果。`seed` 和 `parser_git_commit` 都是 null。没有 Git HEAD。

Appliances 解析器只用于离线夹具。主数据下载成功，没有下载或发布 appliances。已验证的 SYN 文件没有重新生成。距离、UPAA、下界、索引、搜索和 `GUARD_D2` 没有修改。`environment_certified()` 仍返回 false。

## ADR-DATA-004 固定查询 workload

- 日期：2026-11-28
- 来源：规范 §11、§12 DATA-004、§15.3、§16.2 和 §16.6。没有新增组员签字。
- 决定：正式查询按全部合法窗口不放回均匀抽样。rank 顺序是 `series_id, length, start`。不先抽 series 再抽起点。候选不足时拒绝，不补齐。不构造 C 个候选对象。

`make_queries(store, lengths, num, seed, mode)` 保持为位置签名。数据身份、输出目录、`query_length` 和 `noise_ratio` 使用 keyword-only 参数。这是暂定签名。API Freeze 仍是 `NOT_FROZEN`，规范文件不改。

构造公式是 `noise_std = noise_ratio * population_std(source_window)`，再 `query = scaled + standard_normal(query_length) * noise_std`。`noise_std == 0` 时不调用噪声生成器。查询保存为原始尺度 float64，不做 z-normalization。源窗口只记录 provenance，不保证 Top-1，也不从检索集合中排除。

Core 固定为 SYN 5k 和 GAP 5k 各 20 条，种子 20261125。Pilot 从单独发布的 1k store 各抽 5 条，种子 20261124。1k store 使用自己的 version，不沿用 5k 身份。同一 workload 给后续 E2–E6 和 E10 复用，不按方法或 N 重新抽样。E0 使用 tiny 子集上的 5 条固定查询，另有一条长度 47 的正确性查询，不进入计时 workload。

发布使用唯一临时文件和 `os.link`；hard link 不可用时用 `O_CREAT|O_EXCL`。相同字节复用，不同字节拒绝覆盖。`query_sha256` 是 `.npy` 文件哈希。`workload_sha256` 排除自身字段。manifest 文件哈希写在 sidecar，并在 sidecar 存在时由 loader 核对。没有 Git HEAD 时 `generator_git_commit` 为 null。

不生成 appliances 查询。不运行 EXT-001 或正式 benchmark。不实现 Algorithm 2。不修改距离、下界、索引、搜索、`GUARD_D2` 和已发布的 5k、20k、50k 数据 manifest。`environment_certified()` 仍返回 false。RSS 测量在 DATA-004 结束时仍是 `RSS_MEASUREMENT_UNVERIFIED`，核对记录在 ADR-EXP-001。

## ADR-EXP-001 Benchmark harness

- 日期：2026-11-28
- 来源：规范 §11.3、§12 EXP-001、§13、§16.2–§16.6 和 §17.3。没有新增组员签字。
- 决定：supervisor、worker、CLI、ground truth cache 和原始结果目录按 `docs/benchmark_contract.md` 与 `docs/resource_monitoring.md` 实现。不改距离、UPAA、下界、索引、搜索和 `GUARD_D2`。不实现 Algorithm 2，不开启生产剪枝，不写入 `results/formal`。

Workload loader 在重算聚合哈希和 sidecar 之后仍拒绝四类篡改：兼容记录重复 `query_id`、`source_length` 不在声明范围内、`workload_version` 与内容不符、`noise_std < 0`。版本按已存储字段重算，不用当前 `workload.py` 的哈希改写已发布身份。sidecar 改为必需。`O_EXCL` 回退没有 hard link 的原子可见性，同一目录只允许一个写入者；失败时删除本次新创建的 manifest 和 sidecar。

`real_data.py` 里未完成前缀的尾部缺失统计有一个独立反例。它记为 deferred，不重新发布现有 GAP，也不在本阶段扩展 DATA-003。

E0 的 oracle 对照把完整候选排序交给 TEST-001 的 `assert_rankings`。只比较截断后的 Top-K 集合会把边界近并列误判为失败。正式 reference 仍是优化 `exhaustive_search`。缓存不覆盖旧证据，也不代替 exhaustive 的 `query_ms`。

RSS 核对使用 0 字节与 32 MiB 对照、子进程夹具、低阈值软硬限制、三类超时和崩溃清理。差值约 31.81 MiB，child PID 在进程树中，leftovers 为空。因此本机不再保留 `RSS_MEASUREMENT_UNVERIFIED`。这仍是 sampled peak。正式结果发布还需要稳定代码版本、组员复核、实验范围确认和明确的无剪枝声明。当前这些条件都没有满足，正式实验准备状态不是 READY。

`environment_certified()` 仍返回 false。Human Review 仍是 PENDING。API Freeze 仍是 `NOT_FROZEN`。

## ADR-EXP-002 Pilot 校准和正式门槛

- 日期：2026-11-28
- 来源：规范 §12 EXP-002、§13、§16.2–§16.6、§17 和 §19，以及 EXP-001 外部审查。没有新增组员签字，也没有把技术说明写成批准。
- 决定：reference cache 使用 schema 2。读取时核对完整内部键、文件名摘要和请求身份，并用当前 store 独立计算 C。整数必须是真正的 `int`。距离必须有限且非负。旧缓存不覆盖。实际 reference 计算放进受监督 worker，不在 supervisor 进程里直接调用 `exhaustive_search`。

`query_end` 到达时立即做正确性核对并落盘。正确性失败停止该 worker 和后续调度。构建状态与 worker 最终状态分开。`worker_done` 不能单独证明成功。进程清理放在 `finally`。

RSS 不跨阶段补值。查询窗口没有样本时为 null。空 PID 列表不记成成功的 0。`psutil` 错误计入 `sample_failures`。来源窗口必须同时匹配坐标和字节 SHA256。

跨配置调度使用 `run_schedule`。软限制阻止更高 `scale_rank`。硬限制、遗留进程或正确性失败停止后续运行。E1 已按 1k 然后 5k 实际完成。预算由这些测量估计，候选数线性外推只作排期。50k 不预留。

正式目录的拒绝逻辑保留。`formal_release_status()` 继续是 `ready=false`。EXP-002 Pilot 是 `COMPLETED_PENDING_REVIEW`。Formal Experiment Readiness 是 `NOT_READY`。Formal Core 是 `NOT_STARTED`。不把 E1 写成 EXP-002 全部完成。

不修改 canonical 距离、数学下界、`GUARD_D2` 或索引数学语义。不新增依赖，不开启生产剪枝，不实现 Algorithm 2。`environment_certified()` 仍返回 false。Human Review 仍是 PENDING。API Freeze 仍是 `NOT_FROZEN`。

## ADR-EXP-002b 正式放行计算和 E9/E10 预算

- 日期：2026-11-28
- 来源：规范 §12 EXP-002、§13、§14.2 第 17–18 项、§16、§17 和 §19。没有新增组员签字，也没有填写批准记录。
- 决定：`formal_release_status()` 按证据计算，不再固定返回 `ready=false`。缺少 HEAD、人工复核、范围接受或身份不一致时，CLI 和 `run_experiment` 都拒绝 `results/formal`。批准文件必须在它所绑定的 commit 之外。模板和 `test_fixture=true` 不能给本仓库放行。当前本机结果是 `ready=false`，原因是 `no_head` 与 `missing_approval`。

`query_ids` 和 `extra_query_ids` 各自拒绝内部重复，二者仍不得相交。`SearchStats` 计数字段必须是非负 `int`。未认证环境逐项要求五个 pruned 字段为 0。`query_ms` 必须有限且非负。

Reference worker 的软限制写入统一 gate，并阻止更高 `scale_rank`。Reference 和 method worker 启动前都复查可用 RAM 和输出盘剩余空间。`execute_job` 的 `finally` 覆盖启动后的事件循环。成功退出时用 PID 加 `create_time` 核验子进程；创建时间对不上的 PID 不终止。Reference 的 `query_end` 必须属于预期 `query_id`/`K`，重复结果拒绝。`input_identity` 确认且 worker 干净退出之前不发布成功缓存。

EXT-001 最低验收矩阵是 rho `[0.0, 0.95]`、seeds `[101, 102, 103]`、N=5000、burn-in 256、每个 seed 10 条查询、2 repeats、K=1。2 rho × 1 seed 只作校准。最低方法是 exhaustive、block 和 envelope；USI 是预算允许时的附加项。查询使用独立 innovation stream，同一 seed 的各 rho 使用配对 innovations。DATA-002 的长度 17、无 burn-in tiny fixture 不是这份数据。E10 预留一条真实 GAP 查询的 K=5 穷举核对。这些秒数是规划代值。本阶段不生成扩展数据，不开始 EXT-001。

E2 和 E3 没有运行。正式准备仍是 `NOT_READY`，Formal Core 仍是 `NOT_STARTED`。不修改 canonical 距离、数学下界、`GUARD_D2` 或索引数学语义。`environment_certified()` 仍返回 false。Human Review 仍是 PENDING。API Freeze 仍是 `NOT_FROZEN`。

## ADR-EXP-002c 累计正式预算和身份快照

- 日期：2026-11-28
- 来源：Phase 22 对正式运行管理的要求。本提示没有提供负责人的 Git 身份、组员复核原文或范围接受记录，所以没有把技术实现写成批准，也没有建立 commit。
- 决定：正式墙钟写入 `results/formal/budget_ledger.json`。这份文件是运行记录，不进入它所计量的源码版本。后续调度读取已消耗时间。Worker deadline 不超过当时剩余预算。701 秒预留按 E6 239 秒、EXT-001 最低矩阵 445 秒、E10 17 秒拆开；开始执行某一项时释放该项。CLI 正式入口使用 `run_schedule`。

正式 run 保存批准文件字节和 SHA256。规范配置哈希继续用 canonical JSON；原始文件哈希另记为 `config_file_sha256`。缺少 lock 文件时原因是 `missing_lock`。正式 worker 只接受真实 search 或 reference，并且 `runtime_certified=false`，同时要有匹配的 `input_identity`。身份在 worker 前后再次核对，变化则 `aggregate_usable=false` 并停止后续调度。

当前 `formal_release_status()` 仍是 `ready=false`，原因是 `no_head` 与 `missing_approval`。E2 和 E3 没有运行。`environment_certified()` 仍返回 false。Human Review 仍是 PENDING。API Freeze 仍是 `NOT_FROZEN`。

## ADR-EXP-002d 单人执行模式

- 日期：2026-11-28
- 来源：项目负责人在剩余作业由一人完成的前提下，确认本次实验范围是 `FUNCTIONAL_NO_PRUNING`，并授权本地 Git checkpoint。没有独立组员复核。
- 决定：`formal_release_status()` 增加 `review_mode=SINGLE_OWNER`。该模式要求 `independent_human_review=NOT_PERFORMED` 和 `owner_scope_acceptance=CONFIRMED`。它记录负责人的范围确认，不把它写成独立源码复核。Git、lock、配置、数据身份、预算、资源、运行中身份变化、生产剪枝禁用，以及拒绝测试替身，这些检查都保留。没有把 `ready` 写死为 true。

批准文件在它所绑定的 commit 之外。`environment_certified()` 仍返回 false。API Freeze 仍是 `NOT_FROZEN`。

## ADR-EXP-002e E2 与 E3 已实际运行

- 日期：2026-11-28
- 来源：checkpoint `96505de01cafc7e00123e9df540972a986b4bb61` 之后，`formal_release_status()` 对四份配置返回 `ready=true`。Review Mode 是 `SINGLE_OWNER`。Independent Human Review 是 `NOT_PERFORMED`。
- 决定：E2 SYN、E2 GAP、E3 SYN、E3 GAP 按现有配置实际执行，结果留在 `results/formal`。成功查询的生产剪枝为 0，`runtime_certified_at_start=false`。USI 和 envelope 的查询中位数慢于 exhaustive，比值小于 1，按实测保留。E4、E5、E6、E9、E10 和 Algorithm 2 没有启动。这次结果记录不在上述 commit 内。`environment_certified()` 仍返回 false。API Freeze 仍是 `NOT_FROZEN`。

## ADR-EXP-003 E6 与 EXT-001 最低矩阵

- 日期：2026-11-29
- 来源：Phase 23 在 `FUNCTIONAL_NO_PRUNING` 下执行 E6 和规范 §14.2 的最低 EXT-001 矩阵。Independent Human Review 仍是 `NOT_PERFORMED`。
- 决定：E6 使用已发布 SYN/GAP 5k 和各自 Core workload 的前 10 条查询。EXT-001 使用 burn-in 256 的配对 AR(1)，查询来自独立创新流，并以 `paired_ar1` 模式记录 provenance。兼容表角色是 `paired_search_store`，`self_match_possible=false`。旧 Core workload 的必填字段和身份保持不变。

正式 E6 绑定 commit `1634b710ff41bc549937db09b0db4c0f862c4051`。正式 E9 绑定 commit `33bdda8ee59ebefa10b6a3b140cb5bd0ee0e9e0d`。两次 checkpoint 都没有修改 distance、bounds、UPAA、block、envelope、search 或 benchmark 计时实现。E6 与 E9 的源码树哈希不同，结果按各自 run 的 `environment.json` 分开记录。

第一次 E9 调度因兼容表缺少检索序列而 `bind_failed`。该失败保留在 `results/formal`，账本没有回滚。修复后的六组结果才进入分布研究。离线宽度和 `sqrt(LB2)/D` 诊断不进入正式查询计时，也不作为生产剪枝证据。三个 seed 上，rho=0.95 的实数包络更宽，离线紧致度更高，正式候选评估数仍是 163449。没有为了贴合原假设更换 seed。

`environment_certified()` 仍返回 false。API Freeze 仍是 `NOT_FROZEN`。E4、E5、E10 和 Algorithm 2 没有启动。批准文件继续留在它所绑定的 commit 之外。

## ADR-EXP-004 剩余正式矩阵和图表

- 日期：2026-11-29
- 来源：Phase 24 在 `FUNCTIONAL_NO_PRUNING` 下补齐 E4、E5、E10 和 EXP-004。Independent Human Review 仍是 `NOT_PERFORMED`。
- 决定：E4 复用已发布 `syn_core` 前 10 条查询，不按规模重新生成。1k 上来源窗口缺失的 self-match 沿用兼容表里的 false。20k 只在 1k/5k 正确且外推低于 §17.3 门槛后运行。E5 对两个长度范围重建索引和 reference，查询数组保持 `gap_core` 前 10 条。E10 固定使用 manifest 第一条查询和 K=5。

正式运行绑定 commit `8a8b162826ac975579e402906cb14d152e8a6b65`。`src/civet` 字节与 E9 相同。E2/E3、E6、E9 的 run 身份不改写。图和汇总从原始 CSV 计算。E6 中部分方法快于 exhaustive、E2 中索引方法慢于 exhaustive，两组都保留。E9 紧致度上升伴随抽样候选上的 sqrt(LB2) 上升，抽样距离中位数基本不变。没有把 6000 个样本当成 6000 次独立实验。

没有运行 50k、100k、`[32,96]` 或 Algorithm 2。`environment_certified()` 仍返回 false。API Freeze 仍是 `NOT_FROZEN`。

## ADR-DOC-001 交付初稿与来源重叠

- 日期：2026-11-29
- 来源：Phase 25。正式 benchmark 不再运行。Independent Human Review 仍是 `NOT_PERFORMED`。
- 决定：来源重叠按同一 `series_id` 上两个半开区间的正长度交集计算。完全相同的窗口另用 `exact_source_match`。这个修正只改派生的 E10 案例文件和说明，不改 `results/formal` 里的 rank、距离或坐标。

图表从既有 CSV 重画，统计定义不变。英文 README、报告初稿、证据表和视频脚本进入仓库。正式批准文件仍然只对它绑定的本地 commit 有效，不能写成其他机器的许可。视频、仓库 URL 和课程提交留空。`environment_certified()` 仍返回 false。API Freeze 仍是 `NOT_FROZEN`。

## ADR-REL-001 本地交付检查

- 日期：2026-11-29
- 来源：Phase 26。不重跑正式实验，不改检索数学，不开启生产剪枝。
- 决定：小型 GAP 处理后前缀随仓库分发，并保留 CC BY 4.0 归属。原始 UCI zip 继续忽略。`--preset all` 不能覆盖已发布 workload，所以 README 不再把它写成首次安装步骤。`results/formal` 的原始目录不修改；可分发副本是脱敏路径后的 `CIVET_experiment_evidence.zip`。

完整 pytest 的两个失败保留为当时的真实结果。它们检查的是当前仓库里的 Git HEAD 和批准文件，不是匹配错误。批准文件仍然不进入它所证明的 commit，也不进入这个 release commit。没有创建远程仓库，没有 push。`environment_certified()` 仍返回 false。API Freeze 仍是 `NOT_FROZEN`。

## ADR-REL-002 正式门禁测试与仓库状态隔离

- 日期：2026-11-29
- 来源：Phase 26.1。不重跑正式实验，不改检索数学，不开启生产剪枝，不放宽 `formal_release_status`。
- 决定：两个门禁测试在 pytest 临时目录中的独立 Git 仓库里构造无 HEAD、无批准文件和批准身份不匹配。测试不再依赖当前仓库没有 HEAD、也没有批准文件。真实 HEAD、提交历史和批准文件都不删除、不移动。

完整 pytest 在 `b13d7fd5762976db23b2ee96aabc5af55c417117` 上是 0 failed，409 passed，1 skipped，1 warning，295.53 秒。`CIVET_experiment_evidence.zip` 仍是 1,268,761 字节，SHA256 `e0329c2804aca4b9aaaa6cb34544768899ae5462f7775fafbf98f1515984b290`。脱敏替换了本地路径，因此脱敏文件的哈希可以不同于原始 provenance 哈希。Git 历史中的作者邮箱会随公开仓库可见；没有重写历史。`environment_certified()` 仍返回 false。API Freeze 仍是 `NOT_FROZEN`。
