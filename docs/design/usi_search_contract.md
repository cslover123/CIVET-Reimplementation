# USI 搜索契约

本文件描述 SEARCH-002 的内存实现。它是论文 Algorithm 1 的静态适配，不是动态磁盘 USI，也不是 Algorithm 2。

## 1. 统一构建

`build_index(store, cfg, method)`：

- `pair`、`block`、`envelope` 交给原来的 `build_flat_index`。
- `usi` 交给 `build_usi_index`。

`build_flat_index(..., "usi")` 继续拒绝。FlatIndex 与 `SearchConfig.method="usi"` 不匹配，也拒绝。

## 2. 可信 USIIndex

只有 `build_usi_index` 能创建 `USIIndex`。链是：

```text
SeriesStore → build_blocks → build_envelopes → build_usi → USIIndex
```

树和索引持有同一张 `EnvelopeTable`。浮点 BlockTable 在构建后丢弃。原始序列不复制。`numeric_nbytes` 等于 Envelope 数值字节加树数组字节，共享的 Envelope 只算一次。

手工 EnvelopeTable、裸 `USI`，或给它们补一个 checksum，都不能成为 `exact_search` 接受的索引。`USI.certified` 保持 false，不能代替下面的剪枝门控。

## 3. 身份

USI 完整性绑定 Envelope 的 refs、block_counts、env_offsets、env_counts、min_lengths、lower_codes、upper_codes、sequential_env_ids、breakpoints，以及 `domain_ok`、`max_abs_z`、两边的 cfg、content fingerprint 和 breakpoint SHA256。每个数组绑定字段名、dtype、秩、shape、布局和分块 memoryview 字节。

`USIIndex.integrity` 再绑定 store fingerprint、树摘要、候选总数、认证标志和唯一字节数。摘要不一致时，公开节点入口和查询入口都在解码前拒绝。对错误组合重算摘要，不能绕过结构核对。

这不能抵御任意进程内的 Python 或 ctypes 篡改。

## 4. 一次校验

一次 USI 查询开始时做完这些事，热路径不再重复：

1. 类型和 method。
2. store 记录。
3. store 内容指纹，只算一次。
4. 对象必须是带构建令牌的 `USIIndex`。
5. 外层索引摘要。
6. Envelope 结构，一次。
7. Block 矩形与真实候选覆盖，一次。
8. 树结构和树摘要，一次。
9. root `candidate_counts`。
10. query 校验和 canonical 向量。
11. 新的 TopK、processed 和 scratch。

不在每个节点上重算整库指纹、整表 Envelope 审计、整树 hash、`prepare_query` 或 SAX 断点。热路径使用 `_node_lb2_trusted`，直接索引已经审计过的断点。它和公开 `node_lb2` 在同一输入上数值相等。Root 的常数 0 不跑 gap 内核，也不记 `bound_calls`。

## 5. 查询准备

需要节点优先级，或者剪枝门控可能打开时，调用一次 `prepare_query`，精确评分复用其中的 `z_by_length`。`max_visit=0` 且剪枝不能打开时，只做 canonical `prepare_scaled`，`bound_calls` 为 0。

Canonical 数值失败抛出 `NumericalError`，不返回部分 exact 结果。仅索引特征无法确认时，优先级用 `0.0`，并关闭之后的剪枝。不把 NaN 或负数放进 heap。

## 6. Frontier

最小堆的元素是 `(priority, node_id)`。先比数值，相等时比较小的 node id。Root 以 `(0.0, 0)` 入堆。每个节点最多入堆一次、弹出一次。弹出的 priority 缓存在这次查询里，重复读取不计 `bound_calls`。

不使用降序堆、负号反转、对象地址或集合遍历顺序。不把 D 和 D² 混用。

## 7. Equation 22

```text
t = floor(cfg.lengths.lo / m)
LB_node² = t / (m * (t + 1)) * sum(interval_gap²)
```

系数来自全局 `lo`。节点下界不加 guard。删除决定复用 `can_prune`：`LB² > nextafter(U + GUARD_D2, +inf)`。Heap 未满、阈值无穷、下界无法确认或环境未认证时不删。不用 `>=`，不把第 K 名的普通 D² 当成阈值。

## 8. max_visit

`0` 跳过 seed。`visited_nodes`、`visited_leaves`、`seed_exact_evaluated` 和 `pruned_node` 都是 0，然后按 Envelope 顺序 refinement。

`1` 和 `5` 分别最多展开 1 个和 5 个非空叶。`None` 不限制叶数。被节点下界剪掉、没有展开的叶不占预算，也不计入 `visited_leaves`。

`visited_nodes` 是弹出的不同节点数，包括被剪掉的节点。`visited_envelopes` 是 `check_env_once` 单独处理完的 Envelope 数，包括 Envelope 级剪枝。被节点整棵标记的 Envelope 不计入。

空树不把 sentinel root 放进 seed。计数为 0，`matches=()`，`is_exact=True`。`-1` 在 `SearchConfig` 构造时拒绝。

达到预算后不返回 seed 的 Top-K。剩余 Envelope 进入 refinement。因此不同 `max_visit` 的最终 `Match.key` 必须相同。

## 9. Advisory 与认证剪枝

删除候选必须同时满足：

```text
certified_pruning
environment_certified()
index.built_certified
可信构建令牌
store 指纹
索引完整性
Envelope 覆盖
树结构
domain_ok
本次查询准备的 cache
abs(z) <= 32
```

`built_certified` 只有构建开始和构建结束时 `environment_certified()` 都为真才为真。两个布尔值不是完整的运行环境证明。查询时重新检查当前环境。未认证构建不能事后获得剪枝资格。真实函数继续返回 false。没有 `force_certified`、环境变量或 CLI 开关。

未认证时，只要 `max_visit` 不是 0，仍可用 Equation 22 作为访问优先级。`TopK.certified` 保持 false，`pruned_node` 和 `pruned_env` 为 0，全部候选最终精确评分。用户把 `certified_pruning` 设为 false 时也保留这个顺序，并且不把“用户主动关闭”记成额外的 fallback。请求剪枝但门控失败时，仍按原有语义增加 `uncertified_fallbacks`。

## 10. check_env_once

同一个函数服务 flat envelope、seed 和 refinement。未处理的 Envelope：先看当前是否允许剪枝；允许时计算 Equation 15–16；安全则增加 `pruned_env` 并标记完成；否则用已有 tile 内核评分，更新同一个 TopK，并增加 `exact_evaluated`。

`processed` 使用 0 未处理、1 单独完成、2 节点剪除。后两种再次调用都是空操作，不增加 exact、pruned、visited 或 heap 计数。

## 11. 子树处置

节点剪枝成功时，用 `[env_begin, env_end)` 和 `leaf_env_ids` 找到后代 Envelope。它们必须都还是未处理，否则抛出 `RuntimeError`。`env_counts` 之和必须等于 `candidate_counts[node]`。然后把这些 Envelope 标成节点剪除，`pruned_node` 增加真实候选数。不展开该节点，不重评成员，也不增加 `pruned_env`。

本阶段不实现“frontier 最小值已经超过阈值就立刻返回”。节点逐个弹出。frontier 空了以后，若 Envelope 都已终态，refinement 没有剩余工作。

## 12. Refinement

Seed 结束后 `current_phase` 改为 refinement，按 `sequential_env_ids` 处理未完成的 Envelope。复用同一个 TopK、阈值、查询向量、校验结果、scratch 和 processed。不清空 TopK，不重评 seed 已完成的 Envelope，不把未访问的 frontier 当成已剪，也不把剩余 `max_visit` 用到 refinement。

Flat envelope 和 USI 使用同一张表的同一顺序。差别只在树和 seed。

## 13. CP-003

成功的 USI ED 查询满足：

```text
total_candidates = exact_evaluated + pruned_env + pruned_node
exact_evaluated = seed_exact_evaluated + refinement_exact_evaluated
pruned_pair = pruned_block = pruned_start = 0
```

`total_candidates` 来自 `candidate_count(store)`。每个候选只有一个终态。局部 tile 淘汰和 `upper_d2` 重算不是剪枝，也不是新的 exact。`C=0` 时 `pruning_ratio` 是 `None`。结果数量是 `min(K, C)`，`Match.key` 严格升序。不变量失败抛出 `RuntimeError`，不改计数来凑等式。

## 14. 条件正确性

论证见 `docs/design/math.md` §30。认证关闭时，正确性来自完整枚举和精确评分。已测输入上的 parity 不是全输入证明。

## 15. 失败

某个下界算术无法确认，而此前门控仍成立：当前下界不用于剪枝，撤销之后的剪枝，`topk.certified=False`，增加 `uncertified_fallbacks`，已做的安全剪枝保留，其余候选继续评分。

若构建认证、身份、覆盖、`domain_ok` 或环境前提其实不成立：查询失败，不返回 `is_exact=True`。本阶段不从半截状态重跑一遍无剪枝搜索。

处理中的异常把 `SearchState` 标成 failed 和 closed。不能再次 finish，也不能返回部分 exact 结果。

## 16. 内存和复杂度

额外持久空间：frontier 最坏 `O(V)`，processed `O(E)`，TopK `O(min(K,C))`，已有 QueryCache 和 tile scratch，节点解码缓冲 `O(m)`。不分配 `C×hi`、`C×m` 或 `C×3`。

`visited_nodes` 只计算从 frontier 弹出的节点，记为 `V_pop`。入堆的节点数是 `V_push`，可以大于 `V_pop`，因为 `max_visit` 会留下尚未弹出的孩子。那些已计算优先级、但没有弹出的节点不是 `visited_nodes`。

优先级与堆的成本是：

```text
O(V_push * m) + O((V_push + V_pop) * log V)
```

另计一次完整审计、指纹、Envelope 检查、子树标记和实际精确评分。可信路径按深度直接索引断点，不在每个节点上重跑 `make_breakpoints`，也不对每一维重验整张断点表。

构建工作集估计见 `docs/design/usi_contract.md`。它不是 RSS。本阶段 RSS = Not Measured。

## 17. 与论文实现的差别

论文 USI 可以动态插入并落在磁盘上，refinement 可以表现为顺序 I/O。这里是一次性内存树。Refinement 是内存里按 `sequential_env_ids` 扫描，不冒充磁盘顺序读。分裂启发式是已记录的工程规则。没有实现“整个 frontier 都可剪就提前返回”。

## 18. 尚未实现

Algorithm 2、起点过滤、DTW、近似 API、动态插入和磁盘 USI 都没有实现。`enhanced_filter=True` 继续拒绝。生产认证剪枝保持关闭。
