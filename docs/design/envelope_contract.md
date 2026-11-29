# Envelope 暂定契约

记录日期：2026-11-27。这是 INDEX-003 的工程契约，不是 API Freeze。原规范把 `envelope_box` 写成返回 `BoundBox`。CP-004 的暂定选择是返回 `DecodedBox`，因为 `BoundBox` 拒绝无穷端点。规范文件没有改。

## 函数

```python
def build_envelopes(blocks: BlockTable, cfg: IndexConfig) -> EnvelopeTable

def envelope_box(table: EnvelopeTable, eid: int) -> DecodedBox

def decoded_box_lb2(query: QueryCache, box: DecodedBox, min_length: int, m: int) -> float
```

`decoded_box_lb2` 和 `DecodedBox` 在 `civet.bounds`。Envelope 构建在 `civet.envelopes`。

`build_envelopes` 要求 `type(blocks) is BlockTable`、`type(cfg) is IndexConfig`，并且 `blocks.cfg == cfg`。它不接收 `SeriesStore`。结构合法只说明数组形状、网格、计数加总、最短 `length0` 和断点哈希彼此一致。它不能证明 refs 覆盖了某个 store，也不能证明 counts 或浮点盒来自真实窗口。`certified` 固定为 false。`domain_ok=True` 不改变这一点。

## EnvelopeTable

数组行保持 invSAX 分组顺序。

| 字段 | dtype | shape |
|---|---|---|
| refs | int64 | `(B, 3)` |
| block_counts | int64 | `(B,)` |
| env_offsets | int64 | `(E+1,)` |
| env_counts | int64 | `(E,)` |
| min_lengths | int64 | `(E,)` |
| lower_codes | uint8 | `(E, m)` |
| upper_codes | uint8 | `(E, m)` |
| sequential_env_ids | int64 | `(E,)` |
| breakpoints | float64 | `(2**bits+1,)` |

另外保存 `cfg`、输入 BlockTable 的 `content_fingerprint`、实际断点表的 SHA256、`domain_ok`、`max_abs_z` 和 `certified=False`。派生属性是 `n_blocks`、`n_envelopes`、`total_candidates` 和 `numeric_nbytes`。

`B=0` 时 `E=0`，`env_offsets` 是 `[0]`，codes 的 shape 是 `(0, m)`。不制造假的空 Envelope。空表上的 `envelope_box` 会拒绝。

持久数组是只读、C-contiguous、bytes 持有的快照。`setflags(write=True)` 失败。shape、dtype 和 strides 仍可能被改写。公开入口会再检查这些字段。

默认表不保留原 `BlockTable`、Block 浮点盒、逐 Block 的 SAX codes、invSAX key 或排序下标。调用者可以自己留着 BlockTable 做对照。`del blocks` 是否立刻降低 RSS 取决于还有没有其他引用。

## 排序、分组和顺序

每个 Block 用现有 `encode` 和 `invsax_key` 得到 key。输入 refs 已严格递增，稳定的 key 排序就等于 `(key, series_id, start0, length0)`。`series_id` 按有符号整数比较。相同 key 不合并 Block。

`E = ceil(B / ws)`。第 `e` 组是排序后的 `[e*ws, min((e+1)*ws, B))`。尾组保留真实数量。分组是全局的，一个 Envelope 可以包含多条序列，但每个候选仍只来自自己的序列。

`env_counts` 是组内真实 `block_counts` 之和，不是 `ws*W*H`。`min_lengths` 是组内最小的 `length0`。它不是 Node 的全局 `lo`。

`sequential_env_ids` 按组内最小的完整 `(series_id, start0, length0)` 排序，再用 `eid` 打破剩余并列。不能用组内第一行代替最小 ref。这是内存中的细化顺序，不是论文磁盘 I/O。

## 断点身份

每次构建调用一次 `make_breakpoints(cfg.sax_bits)`。编码和解码都使用保存下来的那一份。SHA256 直接对这份表的 little-endian float64 `tobytes(order="C")` 计算。本机是 Windows little-endian。相同的 `bits` 配上一份被改过的表，哈希不同，不能当成同一张表。`envelope_box` 不再调用 `norm.ppf`。

本次 `b=8` 的实际 SHA256 是 `5eac1be46e47e524852e8a6f1dd23c530d15856b70919d3a85f74b8aa1036467`。NumPy 1.26.4，SciPy 1.13.1。

## 解码和下界

`envelope_box` 用 Python `int` 读取 `breaks[lower_code]` 和 `breaks[upper_code + 1]`。`uint8` 255 加 1 之后是 256，不会绕回 `breaks[0]`。结果是 `DecodedBox`，可以含有真正的 `±inf`。

`decoded_box_lb2` 使用 Equation 15–16。查询盒仍是有限 `BoundBox`。求和复用现有向下舍入内核。无法确认的算术返回 `0`。这里不加 `guard_d2`。正的下界仍然不能剪枝，因为 `environment_certified()` 继续返回 false。

公开 `envelope_box` 会复查整张表，成本里包含这次检查。SEARCH-001 在一次查询里只做一次表审计，然后按行解码。

`_audit_table` 要求 offset 正好是固定 `ws` 分组，并且 `sequential_env_ids` 等于每组最小完整 ref 的顺序。offset 先检查是否落在 `[0, B]`，再用来访问行。只是一个排列、或各组 count 之和碰巧相等，都不再通过。非法输入抛出 `ValueError`。

## 内存和复杂度

计划中的 Envelope 数值载荷是

```text
32*B + (32+2*m)*E + 8 + 8*(2**bits+1)
```

这不含 Python 对象头。分配前还会估计输入 Block 载荷、输出快照、固定宽度 key 的字节和 `sys.getsizeof` 看到的 key 对象、排序临时空间、长度为 `m` 的组内工作向量，以及排序整数、最小 ref 元组、唯一性集合、排列检查列表和分组临时列表。`sys.getsizeof` 取的是当前解释器里一个样本对象的大小，含分配器头，不代表其他平台，也不等于 RSS。估计值达到 4 GiB 就抛出 `MemoryBudgetExceeded`。`build_envelopes` 看不到进程里的原始序列、JIT 和其他对象，所以通过预检不表示 RSS 小于 6 GiB。

SEARCH-001 同一次回归里，`N=1000` 诊断的这个估计是 329597 字节。数值载荷没有变：Block 96000 字节，Envelope 28464 字节。

实际工作是 `B` 次端点编码、invSAX 位交错、`B` 个 key 的排序、`O(B*m)` 的极值归约、`E` 次 Envelope 编码，以及 `E` 个最小 ref 的排序。Python 大整数移位随 key 变长。这不是论文里的 ULISSE 构建复杂度。

## 后续使用

INDEX-004 应复用表上保存的断点，不能另生成一张同 bits 的表。SEARCH-001 已经在使用下界之前核对 store、配置、候选覆盖和构建来源。可信上下文建立后，成员遍历使用共享的裁剪迭代器，不再为每个 Block 重扫整条序列的有限性。
