# Flat exact search 契约

> 本文记录 SEARCH-001 的 flat 路径；SEARCH-002 的统一构建和 USI 检索见 [usi_search_contract.md](usi_search_contract.md)。以下“以后”或“暂定”描述属于当时的实现阶段，不表示最终版本不支持 USI。

本文件记录 SEARCH-001 的暂定工程接口。它不是 API 冻结，也不是 USI 或 Algorithm 2。

## 公共入口

`civet.search.TopK`：

- `offer(match, upper_d2) -> bool`：插入或替换时返回 true。
- `threshold2() -> float`：保留数小于 `k` 时是 `+inf`，否则是当前保留候选 `upper_d2` 的最大值。
- `sorted() -> tuple[Match, ...]`：按 `Match.key` 升序。

`civet.index.build_flat_index(store, cfg, method) -> FlatIndex` 是唯一能标记可信构建来源的入口。`method` 只能是 `pair`、`block`、`envelope`。`usi` 抛出 `ValueError`，不会被改写成 envelope。

`civet.search.exact_search(store, index, q, search_cfg) -> SearchResult` 使用 index 上的 `IndexConfig` 作为长度和分段参数。`SearchConfig` 提供 `k`、`method`、`certified_pruning`、`max_visit` 和 `enhanced_filter`。没有第二份查询 `IndexConfig`。`search_cfg.method` 必须等于 `index.method`。`enhanced_filter=True` 抛出 `ValueError`。

`max_visit` 为 0、1、5 或 `None` 时，三种 flat 模式都返回同一份完整结果。它不提前停止。

`check_env_once(state, eid)` 是给以后 SEARCH-002 复用的内部入口。`prepare_flat_search` 和 `finish_flat_search` 负责一次校验和最终记账。公开搜索按 `sequential_env_ids` 调用它。同一个 eid 再调用是空操作：不重复评分、不重复增加 `pruned_env`、不重复更新 heap、不重复增加 `visited_envelopes`。漏掉某个 Envelope 时，结束阶段发现终态和不相等并抛出 `RuntimeError`，不返回 `is_exact=True`。

这些符号没有放进 `civet.__all__`。

## 排序和 TopK

完整键是 `(distance, series_id, start, length)`。较小者更优。heapq 保存的是取负后的 Python int，包括 `series_id`、`start` 和 `length`。`INT64_MIN` 的相反数是 Python 大整数，不在 int64 里溢出。

距离不用平方，也不用 `upper_d2` 排名。没有 `round`，也没有 `isclose` 合并近并列。相等距离由 series id、start、length 决定。合法重叠窗口和查询来源窗口都保留。

`k` 必须是 1 到 `2**63-1` 的整数。`bool`、浮点、0 和负数被拒绝。`K=1` 和 `K>C` 都可以。heap 只增长到实际保留的数量，不按用户给出的巨大 `k` 预分配。剪枝资格仍看原始 `k`：保留数小于 `k` 时 `threshold2` 是 `+inf`，`K>C` 时 heap 永远不满。

当前保留集合里的同一个 `(series_id, start, length)`：

- 距离和 `upper_d2` 都相同：忽略，返回 false，不增加结果。
- 距离或 `upper_d2` 不同：抛出 `ValueError`，不生成第二条结果。

已经被淘汰的身份可以再次 `offer`。集合只保存当前保留的身份，空间 `O(K)`。

`upper_d2` 必须是非负浮点。`NaN` 和负数抛出 `ValueError`，不会被改成 0。`+inf` 可以保留；只要它还在 heap 里，`threshold2` 就是 `+inf`，`can_prune` 返回 false。

`threshold2` 直接读缓存，是 `O(1)`。插入时更新最大值及其出现次数。淘汰的不是当前最大上界时，计数不变，`O(log K)`。淘汰唯一的最大上界时，对当前 heap 重算最大值，`O(K)`。因此 `offer` 的最坏复杂度是 `O(K)`。没有无界的懒惰辅助 heap。

只有 `would_accept` 为真的候选才计算 `upper_d2`。tile 局部淘汰的候选已经完成 canonical 距离，计入 `exact_evaluated`，但不计算上界。进入全局 heap 的候选会再用同一套 canonical normalize 重算一次 `z` 来得到 `upper_d2`。这次重算不增加 `exact_evaluated`。

## FlatIndex

`FlatIndex` 保存 `cfg`、`method`、`content_fingerprint`、`total_candidates`、对应的表或 `None`、`domain_ok`、`built_certified`、`integrity` 和 `numeric_nbytes`。原始序列不复制。`built_certified` 只记录构建那一刻 `environment_certified()` 是否为 true。事后改这个字段会使完整性失败。它不是运行环境证明，也没有用户侧的强制认证开关。

- `pair`：不调用 `build_blocks` 或 `build_envelopes`。两张表都是 `None`。数值载荷是 0。`domain_ok` 是 `None`，因为要在真正算出候选 `z` 之后再检查。
- `block`：保存真实 `BlockTable` 的有限 lower/upper。不建 Envelope。
- `envelope`：先 `build_blocks`，再 `build_envelopes`，然后丢掉浮点 `BlockTable`。

`integrity` 覆盖方法、配置字段、内容指纹、候选总数、`domain_ok`、构建时认证记录、每个数组的字段名、dtype、秩、shape、布局和分块字节，以及 `max_abs_z`。它用来发现构建之后的普通改写。外部用错误表重算出来的校验和不是可信来源，因为 `FlatIndex` 只能由 `build_flat_index` 创建。威胁模型是错误对象、错误配对和普通 ndarray 元数据改写。它不声称能抵抗任意 Python、`ctypes` 或进程内篡改。INDEX-004 已把 dtype 和 shape 写入摘要，并在进入下界内核之前复查 BlockTable 契约。只重算被改写数组的校验和不能恢复剪枝资格。

内容指纹沿用 `blocks.py`：有符号 int64 id、uint64 长度、ASCII `float64`、C-order float64 bytes。相同内容的另一个 store 对象得到相同指纹。数值、id、长度、记录增删都会改变指纹。没有 manifest 路径，本阶段不记录也不伪造 manifest hash。指纹不是数据集 manifest，也不能单独授权剪枝。

## 检索前核对

一次 `exact_search` 的顺序是：类型和模式、一次 store 有限性检查、一次内容指纹、一次索引审计和覆盖核对、一次原始 query 检查，然后才准备查询向量。

覆盖核对确认每个 Block ref 指向真实序列，`start0` 和 `length0` 落在网格上且矩形非空，保存的 count 等于该矩形的整数计数，refs 唯一，非空 Block 数等于网格公式，count 之和等于 `candidate_count`。Envelope 的 offset 必须是固定 `ws` 分组，`env_counts` 等于组内 Block count 之和，`min_lengths` 等于组内最小 `length0`。这个最小 `length0` 就是组内最短成员长度。生产核对不创建全部 `CandidateID`，也不重新标准化窗口。

结构非法、配置不一致、指纹不一致或完整性不一致时抛出 `ValueError`，不用这张索引继续搜索。结构合法但不是 `build_flat_index` 产生的对象，包括一张指纹正确、SAX code 被换成错误值的 `EnvelopeTable`，同样拒绝。不把这种表当成 exact fallback 的候选全集。

## 查询准备

剪枝门控没有全部通过时，调用一次 `prepare_scaled`，不构造 `QueryCache`。门控通过时调用一次 `prepare_query`。`prepare_query` 内部自己调用一次 `prepare_scaled`，搜索不再调用第二次。距离仍是 canonical `D`。已经准备好的 `z_by_length[length - lo]` 按长度复用。不先标准化 query 再缩放。

`QueryCache` 在搜索里再检查一次：每个长度的 lower 不超过 upper，并且 `query.box` 覆盖每一行的逐维最小 lower 和最大 upper。这个检查发现构建后的元数据变化，不证明 cache 来自真实 UPAA。用户传入的 `QueryCache` 不是 `exact_search` 的参数，不能作为认证剪枝来源。

Canonical 标准化失败仍抛出 `NumericalError`，不返回部分结果。若那一次标准化已经成功、只有 UPAA 区间失败，搜索复用这组向量，关闭剪枝，USI 优先级用 0，并完整评分。不会再标准化一次，也不会造一个有限盒子。Block 构建遇到区间失败时仍拒绝整张表。

空 store 和 `C=0` 仍要通过 query 与配置检查。`NaN`、错误 dtype 或非连续 query 会被拒绝。

模块计数 `CALLS` 记录 store 完整检查、指纹、索引完整审计、query 准备和 query 完整检查。一次查询里这些计数各增加 1，不随 `B`、`E` 或 `C` 增长。它们不是 `SearchStats` 字段。

## 认证门控

生产剪枝同时需要：

```text
requested_certified_pruning
AND environment_certified()
AND trusted FlatIndex
AND integrity matches the stored arrays
AND store fingerprint matches
AND candidate coverage matches
AND the query vectors were prepared by this call
AND the represented members and the query z stay inside abs(z) <= 32
```

`environment_certified()` 仍固定返回 false。没有用户开关、环境变量或 `force_certified`。pytest 通过不是认证。指纹相等不是认证。`type(table) is EnvelopeTable` 不是认证。

当前因此：

```text
Runtime Environment Certification = PENDING
Production Pruning Path = IMPLEMENTED_GATED
Production Certified Pruning = DISABLED_UNCERTIFIED_ENVIRONMENT
```

用户请求 `certified_pruning=True` 但门控失败时，`uncertified_fallbacks` 至少增加 1，然后精确评分全部候选。用户自己设 `certified_pruning=False` 时这个计数是 0。普通重叠造成的零下界不计为 fallback。

测试可以把 `civet.bounds.environment_certified` 换成返回 true 的函数，从而走进 `search.py` 里的真实剪枝分支。测试结束后由 monkeypatch 恢复。这条路径使用真实索引、真实 TopK、真实 lower bound、真实 `upper_d2` 和真实 `can_prune`。它的剪枝计数不是生产实验。

若剪枝已经开始后，某个候选的 `|z|` 超过 32，或下界算术不能确认，则关闭本次查询之后的剪枝，并把 `topk.certified` 设回 false。此前已经做成的剪枝必须当时就满足前提。`+inf` 上界不额外增加 fallback，它只是让阈值变成无穷，之后不再剪枝。

`can_prune` 仍是 `lb2 > nextafter(threshold2() + GUARD_D2, +inf)`。`GUARD_D2` 仍是 `1e-8`。比较是严格大于。heap 未满时不计算无意义的下界，也不把跳过的计算记成 `bound_calls`。

## 三种模式

未启用剪枝时，三种模式精确评分同一批合法候选。

`pair` 按序列 id、长度、起点遍历。剪枝开启时，对同一个 canonical `z` 先做外扩 UPAA，再算 `floor(l/m)/l * sum(gap^2)`。不能剪就用这个 `z` 做 canonical `D`。这条控制循环是正确性版本，不是优化内核。`Optimization Status = PENDING`。关闭剪枝时走与穷举基线相同的 tile 内核，不计算 pair 下界。`pruned_block`、`pruned_env`、`pruned_node`、`pruned_start` 和 `visited_envelopes` 都是 0。

`block` 按表中的 ref 顺序访问。下界用查询有限盒和保存的有限 Block 盒，`min_length` 是 `length0`。剪掉时 `pruned_block` 增加真实 count，不访问成员距离。否则按裁剪网格走 tile。默认不再做 pair 剪枝。其他剪枝计数是 0。

`envelope` 按 `sequential_env_ids` 调用 `check_env_once`。下界用表上保存的断点解码，`uint8` 先转成 Python int 再加 1，保留真正的 `±inf`，不重新调用 `norm.ppf`。`min_length` 来自 `min_lengths`。系数是 `t/(m*(t+1))`。剪掉时 `pruned_env` 增加真实 `env_counts`。否则只遍历该组的 Block 成员。默认不保留浮点 Block 盒，也不做 Block 或 pair 剪枝。`visited_envelopes` 是完成处理的不同 Envelope 数，包括被剪掉的。

局部 tile Top-K 与全局使用同一套键。一个 tile 内 series id 固定，所以局部 `(distance, start, length)` 与全局全序一致。局部淘汰发生在精确评分之后，不是剪枝，仍计入 `exact_evaluated`。较旧的全局阈值本阶段没有拿来做 tile 内剪枝。

`total_candidates` 来自 `candidate_count`，不从索引 count 反推。一次查询结束时：

```text
total_candidates
= exact_evaluated + pruned_pair + pruned_block + pruned_env
  + pruned_node + pruned_start

exact_evaluated = seed_exact_evaluated + refinement_exact_evaluated
```

本阶段没有 USI seed，所以 `seed_exact_evaluated = 0`，`refinement_exact_evaluated = exact_evaluated`，`visited_nodes = visited_leaves = pruned_node = pruned_start = 0`。

`exact_evaluated` 是实际完成 canonical 距离的候选数。`bound_calls` 是实际执行的下界次数，不是候选数。`heap_updates` 沿用 BASELINE-002：局部 tile heap 的 push/replace 加上全局 `offer` 成功的次数，可以大于 `exact_evaluated`。`uncertified_fallbacks` 是查询级或局部不可认证事件数，不是候选数。

一个候选只有一个终态。生产代码不保存全部终态对象。测试可以打开 `RECORD_TERMINALS` 记录小规模终态；默认关闭。记账失败抛出 `RuntimeError`，不返回 `is_exact=True`，也不改写 `total_candidates`。`C=0` 时 `pruning_ratio` 仍是 `None`。

`NumericalError`、非法索引和 `MemoryBudgetExceeded` 原样抛出。不返回部分 exact 结果，不跳过失败候选。

精确 fallback 的 `is_exact=True` 来自完整枚举和 canonical 评分，不来自数值剪枝认证。

## 内存

不分配 `C×hi`、`C×m` 或 `C×3` 矩阵。tile 容量仍是基线的 4096。scratch 长度是 `hi`。局部 heap 容量是 `min(k, 4096)`。全局 heap 不超过实际保留数。Envelope 的 processed 标记是 `O(E)`。

候选上限仍是 2,000,000。软 RSS 预算 4 GiB，硬限制 6 GiB。静态预检不是 RSS。本阶段没有测量进程 RSS。

Envelope 构建的已知工作集估计在原有数组和 key 对象之外，按 `sys.getsizeof` 计入排序用的 Python int、列表指针、最小 ref 元组、唯一性集合、排列检查列表和分组临时列表。这个数依赖当前 CPython，不等于 RSS。`N=1000` 诊断上的一次估计是 329597 字节，原来的数组估计是 218869 字节。数值载荷仍是 Block 96000 字节、Envelope 28464 字节。

## USI 搜索

`build_index(..., "usi")` 返回 `USIIndex`。`build_flat_index(..., "usi")` 仍拒绝。FlatIndex 配 `method="usi"` 仍拒绝。可信搜索、min-heap、`max_visit`、advisory 优先级和认证剪枝的区别见 `docs/design/usi_search_contract.md`。

`check_env_once` 同时服务 flat envelope、USI seed 和 USI refinement。未处理的 Envelope 可以剪除或精确评分。已经单独完成或被节点剪除的 Envelope 直接返回，不重复计数。节点剪除的候选只计入 `pruned_node`。

未认证时，USI 仍可以用 Equation 22 决定访问顺序。这时 `bound_calls` 可以非零，但 `pruned_node` 和 `pruned_env` 必须是 0。这与 flat 未认证模式的 `bound_calls=0` 不冲突：flat 模式不算 advisory 优先级。Root 的常数 0 不记入 `bound_calls`。

## INDEX-004 对 flat 门控的修正

Block 和 Envelope 的条件剪枝现在同时要求构建时 `built_certified` 和查询时 `environment_certified()`。只在查询时放上认证替身，不能让此前未认证构建的盒子获得剪枝资格。Pair 没有持久盒子，仍按查询和真实候选 `z` 判断。当前真实 `environment_certified()` 仍是 false，所以生产剪枝继续关闭。

`_pair_prunes` 先看 `_upaa_interval_into` 的状态。状态失败时记一次 `bound_calls`，不读取输出缓冲，撤销剪枝资格，然后继续精确评分。这次失败调用不是一次成功的 gap 计算。

`check_env_once` 只在安全剪枝或精确评分完成之后标记 Envelope。处理中抛出的异常把整个 `SearchState` 标成 failed 和 closed。之后不能处理其他 Envelope，也不能 `finish` 成 exact 结果。重复调用不会再次计数。`bool` 和 `np.bool_` 被拒绝。
