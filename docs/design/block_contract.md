# BlockTable 暂定契约

记录日期：2026-11-26。这是 INDEX-001 的工程契约，不是论文规定，也不是 API Freeze。

## 函数

```python
def build_blocks(store: SeriesStore, cfg: IndexConfig) -> BlockTable: ...

def iter_block_ids(ref, store: SeriesStore, cfg: IndexConfig) -> Iterator[CandidateID]: ...
```

`ref` 可以是三个整数的序列，或 shape `(3,)` 的 int64 行。`iter_block_ids` 先检查再返回生成器。成员顺序是起点在外、长度在内。错误 ref 抛出 `ValueError`，不改成最近的合法角点。

## 数组

| 字段 | dtype | shape |
|---|---|---|
| `refs` | int64 | `[B, 3]`，列是 `series_id, start0, length0` |
| `counts` | int64 | `[B]`，每个值都是真实成员数 |
| `lower` | float64 | `[B, m]` |
| `upper` | float64 | `[B, m]` |

`B=0` 时形状是 `(0, 3)`、`(0,)`、`(0, m)`、`(0, m)`。四个数组经 bytes 快照后只读且 C-contiguous。普通 `setflags(write=True)` 失败。这不阻止改写 shape、dtype 或 strides。

`counts` 的和等于合法候选数 `C`。`refs` 按 `(series_id, start0, length0)` 严格递增。`start0` 是 `W` 的倍数，`length0` 在长度网格上。保存的 Block 都非空，端点有限且 `lower <= upper`。

## 其他字段

- `cfg`：构建时的 `IndexConfig`。
- `content_fingerprint`：64 个十六进制字符的 SHA256。顺序是每条记录的 little-endian int64 id、little-endian uint64 长度、ASCII `float64`、该条 C-order float64 bytes。它不是 manifest hash。
- `domain_ok`：构建中每个 canonical `z` 的绝对值是否都不超过 32。
- `max_abs_z`：观察到的最大绝对值。空表是 0。
- `certified`：只能是 false。

数组载荷是 `B * (32 + 16 * m)` 字节。上面的字符串和标量另计，不放进这个数。

## 失败

规范化失败或区间端点非有限时，`build_blocks` 抛出 `NumericalError`，不返回部分 `BlockTable`。`|z| > 32` 但仍有限时保留表示，并把 `domain_ok` 设为 false。

## 构建前检查

`build_blocks` 在计数、指纹和标准化之前检查每条 `SeriesRecord`：id 是合法 int64 且仍然严格递增，values 是一维非空、C-contiguous、只读、bytes 持有的有限 float64。有限性按最多 65536 个元素的块扫描。非法 dtype 不会被转换成 float64。`iter_block_ids` 只复查被引用的那一条记录。这次复查会扫描该序列的全部数值，所以公开接口的成本是 `O(log A + N_series + count)`。以后的搜索应先做一次可信校验，再走内部遍历。本阶段保留这次检查。

已知数组载荷 `P = B*(32+16*m)`。分配前还估计 `2*P` 加 scratch 和原始序列 bytes。`P` 或这个估计达到 4 GiB 软限制时抛出 `MemoryBudgetExceeded`，不分配那组大数组。候选数仍不得超过 2,000,000。这不是 RSS 看门狗，也不保证进程 RSS 小于 6 GiB。

指纹对已经验证的连续 float64 数组使用 `memoryview(values).cast("B")`，不再为每条序列复制一份 `tobytes`。id、长度、`float64` 标记和数值字节的顺序不变。本机是 little-endian。这个摘要仍不是 manifest hash。

SEARCH-001 在每次 `exact_search` 开始时做一次同样的记录检查和一次指纹比对，然后用 `blocks._iter_members` 遍历已经核对过的矩形。它不在每个 Block 上重复公开的 `iter_block_ids` 全序列扫描。公开 `iter_block_ids` 仍保留自己的检查。
