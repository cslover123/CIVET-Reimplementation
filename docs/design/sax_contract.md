# SAX 与 invSAX 暂定契约

记录日期：2026-11-26。这是 INDEX-002 的工程契约，不是 API Freeze。

## 函数

```python
def make_breakpoints(bits: int) -> F64

def encode(values: F64, breaks: F64) -> U8

def decode_prefix(symbol: int, depth: int, breaks: F64) -> tuple[float, float]

def invsax_key(lower_codes: U8, upper_codes: U8, bits: int) -> bytes
```

`bits` 是 1 到 8 的整数。`bool` 和浮点会拒绝。`make_breakpoints` 用 SciPy `norm.ppf` 生成表，两端是真正的 `-inf` 和 `+inf`。返回值是只读 C-contiguous float64。`encode` 和 `decode_prefix` 不再调用 `norm.ppf`。

`encode` 对有限 float64 向量使用 `searchsorted(breaks[1:-1], values, side="right")`。空向量返回空 uint8。NaN 和无穷特征被拒绝。输入数组不修改。

`decode_prefix` 的 `symbol` 是已经取好的 `depth` 位前缀，不是完整 SAX code。`depth=0` 只接受前缀 0，返回 `(-inf, +inf)`。移位使用 Python `int`。返回值可以是无穷，不构造 `BoundBox`，也不把无穷换成有限数。

`invsax_key` 按 `L1,U1,...,Lm,Um` 交错，MSB 在前。字节数是 `ceil(2*m*bits/8)`，高位用 0 补齐，字节序是 big-endian。不同 `m` 或 `bits` 的 key 不混在一起比较。全 0 也保留这个固定宽度。

## 本次断点身份

NumPy 1.26.4，SciPy 1.13.1，Windows little-endian float64。SHA256 是这张表的 `tobytes(order="C")`。它不是跨 SciPy 版本的通用常数。

| bits | cardinality | shape | SHA256 |
|---:|---:|---|---|
| 1 | 2 | (3,) | `41e6510fce8d3f8bb49063e1da06ff8a20553944fff41938796fbf80328fd6a8` |
| 2 | 4 | (5,) | `0cedbd8f013ca9a7f40b5ca1428d08d313394aa26ba3eb03b0611428b25f7443` |
| 3 | 8 | (9,) | `9e6e4f70aeb60262f63b5bc725114aee6dbc38e6d8076d8303956aefa6712ca3` |
| 4 | 16 | (17,) | `9a1089b7cb214d93bce35ed7967ac73c5b45c4f82f6f680a2e039dcb58dba36f` |
| 5 | 32 | (33,) | `312846adc871ca055ccb06bed4aa938be9515513eb999c039d90d3b49f1c0ebd` |
| 6 | 64 | (65,) | `ab1c5d0d1c2d068471b90a797a983cf7c03d52251f0dacada233acacd95c4644` |
| 7 | 128 | (129,) | `a96f10487f03bff51b923036a42240a96f4dd3a85b15915e22eee007081f4ab6` |
| 8 | 256 | (257,) | `5eac1be46e47e524852e8a6f1dd23c530d15856b70919d3a85f74b8aa1036467` |

`b=1` 的实际表是 `[-inf, 0.0, inf]`。`b=2` 的实际表是 `[-inf, -0.6744897501960817, 0.0, 0.6744897501960817, inf]`。`b=8` 的表是 257 个 float64，2056 字节。

## 非法输入

错误 dtype、错误维度、内部 NaN、非严格递增、错误外端点、code 超出 `2**bits`、lower code 大于 upper code、非法 prefix 或 depth，都抛出 `ValueError`。不把 256 收成 uint8 的 0，也不对 prefix 做模运算。

## 开销

公开 `encode` 先用 `O(A)` 检查断点表，再对 `n` 个值做 `O(n log A)` 查找。公开 `decode_prefix` 同样先检查表，然后是 `O(1)` 索引。`invsax_key` 用 Python 大整数逐位左移，开销随位数变长而超过一次机器字移位。默认 `m=8, bits=8` 时，lower 和 upper 各 8 字节，key 16 字节。`m=16, bits=8` 的 key 是 32 字节。这些数字不含 Python 对象头。

## 和有限 BoundBox 的差别

解码盒可以含有真正的无穷。当前 `BoundBox`、`pair_lb2` 和 `box_lb2` 仍要求有限端点。后续 Envelope 若要剪枝，需要单独的 decoded box，或一个接受解码数组的保守下界接口。本阶段没有实现那个接口，也没有 EnvelopeTable。
