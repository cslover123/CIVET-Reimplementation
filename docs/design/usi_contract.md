# 静态 USI 契约

本文件描述 INDEX-004 的内存树。它是 iSAX 风格的静态 bulk 构建，不是论文中的动态插入或磁盘 USI。INDEX-004 当时只实现了节点下界和树结构。后续 SEARCH-002 已实现静态 USI 的 Algorithm 1 适配、seed 与 exact refinement，见 [USI 搜索契约](usi_search_contract.md)。条件节点剪枝代码存在，但生产认证剪枝始终关闭。

## 公共接口

```python
def build_usi(envs: EnvelopeTable, cfg: IndexConfig) -> USI: ...

def node_box(usi: USI, node_id: int) -> DecodedBox: ...

def iter_descendant_envs(usi: USI, node_id: int) -> Iterator[int]: ...

def node_lb2(usi: USI, node_id: int, query: QueryCache) -> float: ...
```

规范草稿把 `node_box` 写成返回 `BoundBox`。这里沿用 CP-004：`BoundBox` 只接受有限端点，SAX/iSAX 解码使用 `DecodedBox`，并保留真实正负无穷。`node_lb2` 只计算 Equation 22，不剪枝、不搜索。

`verify_usi` 和 `describe_usi` 是结构核对与计数辅助函数。它们不授权剪枝。

## 持久布局

树与输入 `EnvelopeTable` 共享同一个对象，不复制 Block refs，不复制原始序列，也不为每个节点保存后代 Python 列表。

| 字段 | dtype | shape |
|---|---|---|
| `lower_prefix` | uint8 | `[V, m]` |
| `upper_prefix` | uint8 | `[V, m]` |
| `depths` | uint8 | `[V, m]` |
| `child_offsets` | int64 | `[V+1]` |
| `child_ids` | int64 | `[V-1]` |
| `env_begin` | int64 | `[V]` |
| `env_end` | int64 | `[V]` |
| `candidate_counts` | int64 | `[V]` |
| `overflow` | bool | `[V]` |
| `leaf_env_ids` | int64 | `[E]` |

`root_id` 固定为 0。节点编号从 0 到 `V-1`。`child_offsets` 是 CSR：节点 `n` 的孩子是 `child_ids[child_offsets[n]:child_offsets[n+1]]`。一棵树有 `V-1` 条边。`leaf_env_ids` 是 `0..E-1` 的一个排列。节点后代是半开区间 `[env_begin, env_end)`。孩子区间连续、不重叠，并且拼成父区间。叶节点没有孩子。

所有持久数组都是精确 dtype、C-contiguous、由 bytes 快照支撑的只读数组。公开入口检查这些元数据。完整性绑定 Envelope 内容指纹、断点 SHA256、配置和上述数组的 dtype、shape 与字节。相同的 `sax_bits` 不是同一张断点表。

`certified` 固定为 false。手工构造的合法 EnvelopeTable 可以建树，但不能变成可信搜索索引。未来 SEARCH-002 的可信链必须是真实 SeriesStore、`build_blocks`、`build_envelopes`、`build_usi`，再进入已经核对过的搜索上下文。

## 空根

`E=0` 时 `V=1`。Root 深度全 0，候选数 0，孩子区间为空，后代区间是 `[0,0)`，`overflow` 为 false，`leaf_env_ids` 为空。`iter_descendant_envs(root)` 为空。`node_box` 是全无穷盒。`node_lb2` 返回 0。非法 `node_id`，包括 `bool` 和 `np.bool_`，被拒绝。

空根是 sentinel。`describe_usi` 不把它计成非空叶，也不把它计成内部节点。`empty_sentinel` 为 true，`leaves` 和 `internal` 都是 0。

## 稀疏根

Root 的 lower、upper 和 depth 全是 0，解码为 `[-inf,+inf]^m`，Equation 22 为 0。

孩子按 lower code 每一维的最高位分组：

```text
root_key = tuple(int(code) >> (bits - 1) for code in lower_codes[eid])
```

只创建真实出现的 key，并按 key 的字典序处理。不分配 `2^m` 个槽。分组刚完成时，第一层孩子的深度全是 1，lower prefix 就是这个 occupied first-bit key。共同位压缩可以让同一个 root child 的某些维深度大于 1。审计检查压缩后的前缀仍属于原来的首位 key，不要求最终深度恰好是 1。`m=512` 且 `E` 很小时，节点数仍与已占用 key 同阶。

## 分裂

这不是论文作者唯一的分裂公式。本实现的确定性规则是：

1. 在下一位同时出现 0 和 1 的维度中，选择不同 lower symbol 数最多的维度。
2. 并列时选择 `min(n0, n1)` 更大的维度。
3. 再并列时选择最小维度编号。

普通分裂只让被选维度的深度加一。0 支的 prefix 是 `parent * 2`，1 支是 `parent * 2 + 1`。移位使用 Python int。两个孩子都非空。其他维度继承父前缀。

若没有任何维度的下一位能分开当前桶，就在原节点上消耗共同位，不插入 unary 节点。每一轮至少增加一个维度的深度。新前缀仍是父前缀的延伸，成员仍留在该区域内。逻辑深度不超过 `m * bits`。

若桶内完整 lower code 向量全部相同，则停止。叶大小可以超过 `leaf_capacity`，此时 `overflow=True`。不按 eid 或上界假造 iSAX 分裂，也不丢弃 Envelope。非 overflow 叶满足 `size <= leaf_capacity`。构建使用显式栈，不提高 `sys.setrecursionlimit`。

非 root 的内部节点正好有两个孩子。Root 可以有一个或多个孩子。因此压缩之后 `V = O(E)`。若将来出现额外 unary 节点，必须报告真实 `V`，不能直接套用这个结论。本阶段的构建没有 unary 节点。

## 上界前缀

对节点 `n`、维度 `j`、深度 `d`：

```text
upper_prefix[n, j] = 0                         if d = 0
upper_prefix[n, j] = max(upper_codes[e, j]) >> (bits - d)
```

`e` 遍历该节点的全部后代 Envelope。`upper_prefix` 可以不同于 routing lower prefix，也可以伸出 lower cell。解码使用 Envelope 上保存的断点表：

```text
lower_j = decode_prefix(lower_prefix[n, j], d, stored_breakpoints)[0]
upper_j = decode_prefix(upper_prefix[n, j], d, stored_breakpoints)[1]
```

因此 lower code 为 0、upper code 为最大符号时，节点可以路由到左侧，而上端点仍然是 `+inf`。

## 覆盖和计数

对每个后代 Envelope：

```text
lower_codes[e, j] >> (bits - depth[n, j]) == lower_prefix[n, j]
upper_prefix[n, j] == max(upper_codes[e, j]) >> (bits - depth[n, j])
```

深度 0 时右移 `bits` 位，两侧都是 0。解码后逐分量、无容差地满足 `node.lower <= envelope.lower` 和 `envelope.upper <= node.upper`。本设计下父节点也覆盖子节点。

`candidate_counts[node]` 是后代 `env_counts` 的 Python int 之和，再写入 int64。父计数等于子计数之和。Root 等于 `EnvelopeTable.total_candidates`。Envelope 个数不是候选个数。

## Equation 22

```text
t = floor(cfg.lengths.lo / m)
LB_node² = t / (m * (t + 1)) * sum(interval_gap²)
```

`t` 来自全局 `lo`，不用后代 `min_length`。Envelope 下界仍用该 Envelope 自己的 `min_length`。Pair 和 Block 下界没有改。实现复用 `DecodedBox`、`decoded_box_lb2`、`_down_sum_gap_squares` 和 `_down_ratio_product`。公开入口先核对身份和结构；同一完整性摘要下不重复走整棵树。不调用 `can_prune`，不修改 `GUARD_D2`。数学不等式不加入 guard。包含链和系数论证见 `docs/design/math.md` §29。

## 完整性

构建时核对 `cfg == envs.cfg`、Envelope 结构、断点字节与 SHA。完整性摘要现在绑定 Envelope 的 refs、计数、offset、长度、lower/upper codes、顺序、断点、`domain_ok`、`max_abs_z`、配置，以及树数组的字段名、dtype、秩、shape、布局和分块字节。`_sound` 只在这份摘要仍然一致时跳过结构遍历，不能跳过 Envelope 身份。公开 `node_box`、`node_lb2`、`iter_descendant_envs` 和 `verify_usi` 在表被替换或 dtype 被改写时拒绝。对错误组合重算摘要后，结构核对仍然拒绝路由不一致的 code。这不是对任意 Python 或 ctypes 篡改的防御。结构核对还包括 `V >= 1`、root 前缀全 0、空树唯一 sentinel、非空树没有空叶、非根恰有一个父节点、root 覆盖全部 Envelope、孩子前缀是父前缀的延伸、root 孩子属于不同的首位 key、非 root 内部节点有两个非空孩子、overflow 叶的 lower code 全部相同、父子解码包含，以及候选计数与后代一致。

错误 leaf 排列、错误 offset、环、错误计数、错误前缀、错误 dtype 或 shape、错误断点 SHA，都在进入 gap 内核之前拒绝。对错误表示重算校验和也不能通过结构核对。正的节点下界不是剪枝许可。

## 复杂度

预检计入输入 Envelope 数值载荷、最坏 `V <= 2E+1` 的树数组，以及与可变数组同时存活的 bytes 快照。草稿的 lower、depth、upper 和 children 列表、root 分组 key、顺序和分区临时 list、显式栈，以及审计用的集合、排列和区间，都按 `sys.getsizeof` 样本计入。这仍不是 RSS，也不是绝对上界。候选上限仍是 2,000,000。软预算 4 GiB，硬限制 6 GiB。超预算在大数组分配之前拒绝。

实际构建对每个过大的桶扫描成员并选择分裂维，必要时逐位压缩。分裂选择是 `O(桶大小 * m)`，沿深度重复。规范里的 `O(E * m^2 * bits)` 只在这种按维扫描、而不是每步对全体 key 排序的实现上使用。本实现不在每步调用排序或 unique。它不是 ULISSE，也不是动态索引构建复杂度。

## 搜索

SEARCH-002 已经实现内存 best-first seed 和 exact refinement。契约在 `docs/design/usi_search_contract.md`。裸 `USI` 或手工 EnvelopeTable 仍然不是可信搜索索引。`certified` 仍是 false。Algorithm 2 没有实现。
