# 本地合成数据

日期：2026-11-28。这些文件是本机用 PCG64 生成的，不是论文原始 SYN 二进制，也不是 10M 实验。

描述：Locally generated Gaussian random walk following the synthetic data distribution described in CIVET.

## 生成器

`generate(kind, n, seed)` 使用 `np.random.Generator(np.random.PCG64(seed))`。它不调用全局 `np.random.seed`。

支持的 kind：`random_walk`、`iid_gaussian`、`constant`、`near_constant`、`ramp`、`sinusoid`、`repeated_motif`、`ar1`。

`random_walk` 是 `cumsum` of `N(0,1)` increments，dtype float64。`ar1` 还要 `rho`，取 0.0、0.7 或 0.95：

```text
x[0] = epsilon[0]
x[t] = rho * x[t-1] + sqrt(1 - rho^2) * epsilon[t]
```

同一个 seed 的不同 rho 共用同一条 innovations。没有 burn-in。`rho=0` 与对应的 IID 序列逐位相同。不要求样本 lag-1 自相关等于 rho。这只是 EXT-001 之前的 helper，不是分布实验数据。

`n` 必须是 1 到 50000 的整数。`n=0` 被拒绝。空 store 是空的 series 列表，不是长度 0 的记录。ramp、sinusoid、constant 和 repeated motif 在检查 seed 之后不再使用它。

NumPy 1.26.4。version 是配置字符串的 SHA256 前 16 位十六进制，前缀 `v1-`。没有使用 Python 内置 `hash()`。`parser_git_commit`、`source_url`、`license`、`download_utc` 和 `raw_sha256` 都是 null，因为没有下载，也没有 Git HEAD。

## syn_rw

种子都是 20261125。三个规模分开保存，没有合成一个 benchmark store。相同 seed 下，较短序列是较长序列的前缀，已实际核对，它们不是独立重复。

默认 `LengthRange(32, 64)` 的候选数 `C = sum(max(0, N-l+1) for l in 32..64)`。三个规模都小于 2000000。

| N | version | C | 文件字节 | processed_sha256 |
|---:|---|---:|---:|---|
| 5000 | `v1-6505ce4863da4670` | 163449 | 40128 | `77b69439a4e0f8425c54a918bc2be6610200b1afce174f7b3c96d5c2d80793c7` |
| 20000 | `v1-0d2f9b8222177560` | 658449 | 160128 | `50c43f84ff4186af79e43b5670f93ada9cacd698ab36326b99dc30c8bfe268a0` |
| 50000 | `v1-9b101f63dc040db1` | 1648449 | 400128 | `f3a521bd6472b6e46044bf64ca10844e5c900593f117b1c45a07a04e7f0201d7` |

路径：

```text
data/processed/syn_rw/<version>/series_000001.npy
data/manifests/syn_rw-<version>.json
```

第二次生成 N=20000 的状态是 `reused`，processed_sha256 与第一次相同。manifest 没有时间戳，因此这次 JSON 字节也相同。

## tiny_correctness

version `v1-6317dc63da721bdc`。27 条序列，1029 个点。processed_sha256 `0feb72d45a7af57bf52e7c31d7d4b42ffe1d587ee40ced5c84297f67cb33f903`。默认长度区间上的 C 是 6655，因为其中多条序列短于 32。

| series_id | 内容 | 长度 |
|---:|---|---:|
| 1 | 常量 | 17 |
| 2 | 近常量 | 17 |
| 3 | ramp | 64 |
| 4 | 正弦 | 64 |
| 5 | IID Gaussian | 64 |
| 6 | random walk | 128 |
| 7 | 重复 motif | 64 |
| 8 | 正弦的正仿射 | 64 |
| 9 | 正弦的负仿射 | 64 |
| 10 | 与 5 相同的内容、不同 id | 64 |
| 11 | 短序列 | 1 |
| 12 | ramp | 2 |
| 13 | 正弦 | 5 |
| 14–16 | AR(1)，rho 0、0.7、0.95，同一 seed | 17 |
| 20–30 | planted motif | 32 或 40 |

空 store 是 `tiny_correctness_empty`，version `v1-6118e7e6ca0ddcd6`，series 为空，total_points 为 0，processed_sha256 `4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945`。没有长度 0 的记录，也没有 NaN 或 Inf。

## Planted motif

基础 motif id 是 `motif-v1`：`[0, 1, 0.5, -1, -0.5, 1.5, 0.25, -0.25]`。窗口由整数 divmod 形式的 Definition 4 缩放，再做仿射。噪声标准差是干净仿射窗口的 population std。测试里的期望窗口用独立整数缩放，不调用生产 `scale_uniform`。

| series | start | length | 角色 | amplitude | offset | noise_ratio | noise_seed |
|---:|---:|---:|---|---:|---:|---:|---:|
| 20 | 0 | 8 | 第一个合法起点 | 2.5 | -0.3 | 0 | 11 |
| 21 | 24 | 8 | 最后一个合法起点 | 2.5 | -0.3 | 0 | 11 |
| 22 | 12 | 8 | 中间 | 2.5 | -0.3 | 0 | 11 |
| 23 | 0, 16, 32 | 8 | 三个不重叠重复 | 2.5 | -0.3 | 0 | 11 |
| 24 | 0 | 5 | 短于 motif | 2.5 | -0.3 | 0 | 11 |
| 25 | 0 | 8 | 等于 motif | 2.5 | -0.3 | 0 | 11 |
| 26 | 0 | 16 | 长于 motif | 2.5 | -0.3 | 0 | 11 |
| 27 | 0 | 8 | 负仿射 | -2.5 | 0.4 | 0 | 11 |
| 28 | 0 | 8 | 无噪声 | 2.5 | -0.3 | 0 | 31 |
| 29 | 0 | 8 | 噪声 | 2.5 | -0.3 | 0.05 | 31 |
| 30 | 0 | 8 | 噪声 | 2.5 | -0.3 | 0.2 | 31 |

无噪声的正仿射窗口，`distance_ed` 小于 `1e-8`。负仿射距离接近 2，不是 0。有噪声的窗口不声称是全库 Top-1。series 20 在 `LengthRange(8, 8)` 上的 canonical Top-1 是 start 0、length 8；这个排名来自 full-sort，不是事先写死的名次。

## 加载

正式文件已用生产 `load_store` 读入。候选数与独立求和一致。没有另写宽松 loader。没有对 N=50000 跑全方法查询。
