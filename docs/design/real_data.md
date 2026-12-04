# 真实数据

DATA-003 发布的是 UCI household power 的时间前缀，正式名称是 UCI household power (GAP-source subset)。它不是论文作者的 GAP 10M 文件，不声称与论文原始序列逐点相同，也不是论文大规模实验的复现。序列没有被复制、插值或拼接到 10M。

## 来源、许可和引用

- 数据集页面：https://archive.ics.uci.edu/dataset/235/individual+household+electric+power+consumption
- DOI：https://doi.org/10.24432/C58K54
- 引用：Hebrail, G., & Berard, A. Individual Household Electric Power Consumption. UCI Machine Learning Repository.
- 许可：CC BY 4.0。使用这些序列时保留上述引用。
- dataset id：`gap_uci`

公开页面描述该数据集有 2,075,259 条一分钟测量，时间大约从 2006 年 12 月到 2010 年 11 月，并且含有缺失值。这是公开元数据。本次没有扫描整个文件，所以不能把下面的前缀计数写成全文件统计。

## 实际下载

命令：

```powershell
.\.venv\Scripts\python.exe scripts/fetch_gap.py --out data/raw/gap_uci
```

第一次执行退出码 0，`status=created`。实际最终 URL 与请求 URL 相同：

```text
https://archive.ics.uci.edu/static/public/235/individual%2Bhousehold%2Belectric%2Bpower%2Bconsumption.zip
```

下载 UTC 是 `2026-11-28T01:23:21Z`。命令墙钟大约 64 秒，落在两次尝试、单次请求超时 60 秒和总预算 180 秒之内。压缩包只有一个成员。

| 文件 | 字节 | 本机 SHA256 |
|---|---:|---|
| `data/raw/gap_uci/household_power_consumption.zip` | 20,640,916 | `9f84b46ade8a2d8e1286ec4b2b6c2987a45a755c59f263be3b3b3d10dfbda3ff` |
| 成员 `household_power_consumption.txt` | 132,960,755 | `4259c9d7ece5dbee9ab8d53682baac68d791c864f0f64a52b4043cb3b90894b7` |

发布者没有在这次下载中提供 checksum。上表是 locally computed SHA256，不是 publisher-provided checksum。`publisher_checksum` 记录为 null。

第二次执行同一命令得到 `status=reused`，`download_utc` 仍是 `2026-11-28T01:23:21Z`。已有文件的 SHA256 不一致时拒绝覆盖。

原始压缩包和 provenance 位于 `data/raw/gap_uci/`，由 `.gitignore` 忽略。

## 文件格式和通道

成员是分号分隔文本。实际表头是：

```text
Date;Time;Global_active_power;Global_reactive_power;Voltage;Global_intensity;Sub_metering_1;Sub_metering_2;Sub_metering_3
```

只提取 `Date`、`Time` 和 `Global_active_power`。其他列不参与拆段。目标通道是 `Global_active_power`，单位 kW。数值保存为 float64。第一行有效值是 4.216。

时间按源行顺序解析为 `%d/%m/%Y %H:%M:%S`。manifest 保存原始本地时间字符串，例如 `16/12/2006 17:24:00`。没有可靠时区证据，所以不附加 UTC，也不转换夏令时。正常相邻间隔是 60 秒。

## 缺失值和时间异常

解析使用 `csv.DictReader(..., delimiter=";")`。一行被拒绝时记录原因并结束当前片段，不静默改值。

- 空字符串、`?`、NaN 和 Inf：记为 `missing_rows`，不保存该值。
- 非法数字、非法日期和列数与表头不一致：记为 `invalid_rows`。
- 重复时间戳：拒绝该行，记为 `duplicate_rows`，结束当前片段。
- 倒序时间戳：拒绝该行，记为 `out_of_order_rows`，结束当前片段。之后只接受严格更晚的时间。
- 已接受时间不是正好 60 秒：记为 `timestamp_gap_events`，新时间点开始新片段。

禁止把有限值筛出来再拼成一条序列，也禁止 forward fill、backward fill、线性插值、把缺失换成 0、跨片段拼接、全局 z-normalization 和删除常量片段。

`split_count` 是选择该前缀期间，因为缺失、非法行、重复、倒序或非 60 秒间隔而关闭片段的次数。截断到 N 和文件结束不算。连续多个缺失行只会在第一次关闭片段时计入 `split_count`，但每一行仍计入 `missing_rows`。因此缺失行数和时间间断次数不是同一个数。

长度为 1 的片段仍然是合法 `SeriesRecord`。它在默认长度区间可以贡献 0 个候选，但计入总点数。不创建空记录。每个片段满足 `end_time - start_time = (n - 1) * 60 seconds`。源行号写在 `segment_audit.json`，不进入 loader manifest schema。

## 前缀选择

一次扫描收集按时间出现的前 50000 个有效点，再切出三个嵌套前缀。较小 N 可以截断最后一个片段。共同的完整片段数组相同；被截断的片段是更大规模中同一 `series_id` 的前缀。不为凑满 N 而跨过缺失边界。三个规模分别是独立 store。

本次扫描在源文件第 50006 行停止，`scan_complete_file=false`。扫描范围内的五个缺失行都是 `?`：

| 源行 | 时间 |
|---:|---|
| 6841 | 21/12/2006 11:23:00 |
| 6842 | 21/12/2006 11:24:00 |
| 19726 | 30/12/2006 10:08:00 |
| 19727 | 30/12/2006 10:09:00 |
| 41834 | 14/1/2007 18:36:00 |

没有非法数字、重复时间戳或倒序时间戳。N=5000 在第一处缺失之前结束，所以它的缺失数是 0。

## 三个已发布规模

默认长度区间是 `LengthRange(32, 64)`。候选数按片段分别计算，窗口不跨片段：

```text
C = sum(max(0, n - length + 1) for n in segment_lengths for length in 32..64)
```

生产 `candidate_count` 与这个独立求和一致。全部 C 都小于等于 2,000,000。N=5000 只有一个片段，所以 C=163449，与单条长度为 5000 的公式相同。这个数字也等于 SYN 5000 的候选数，但数组不同：SYN 的 processed SHA256 是 `77b69439a4e0f8425c54a918bc2be6610200b1afce174f7b3c96d5c2d80793c7`，这里是 `02074dd8...`。N=20000 和 N=50000 因为多个片段，C 低于对应的单序列 SYN 计数。

| N | version | series | 点数 | 片段长度 | C | processed bytes | processed SHA256 |
|---:|---|---:|---:|---|---:|---:|---|
| 5000 | `9f84b46ade8a-ee70a0a047a0` | 1 | 5000 | 5000 | 163449 | 40,128 | `02074dd8395eae7bd936b8e1b9f228f06dbac919c559f609480a0009a746a4e2` |
| 20000 | `9f84b46ade8a-8d6bc99b8ba5` | 3 | 20000 | 6839, 12883, 278 | 655347 | 160,384 | `5438f0c94ebe0889141097ab712a0b45317f29abfa67eb6e46601066c59feb48` |
| 50000 | `9f84b46ade8a-c4ff66779994` | 4 | 50000 | 6839, 12883, 22106, 8172 | 1643796 | 400,512 | `cbc9b1771590af5c83e678ffdfc497a76cb2b8c6aa273091f289c59e4d169efa` |

Manifest 路径：

```text
data/manifests/gap_uci-9f84b46ade8a-ee70a0a047a0.json
data/manifests/gap_uci-9f84b46ade8a-8d6bc99b8ba5.json
data/manifests/gap_uci-9f84b46ade8a-c4ff66779994.json
```

对应 manifest 文件 SHA256 是 `7c9167c4510b51ab562fa20fae23689840f2f4db6068cc34f15bbec353abe3cc`、`03eae5c00a10fc0aa30a30018c895347a91309db8b383ba21cc1b9966803ec70` 和 `7c5704f7458e1c2e9d1998b09e4b3f411b397d4c6cc662bbdf12d6d74f083de0`。manifest 文件哈希和 `processed_sha256` 不是同一个标识。

| N | 起点 | 终点 | 值范围 | 常量片段 | missing | gap events | split | 扫描行 |
|---:|---|---|---|---:|---:|---:|---:|---:|
| 5000 | 16/12/2006 17:24:00 | 20/12/2006 04:43:00 | 0.194 到 7.84 | 0 | 0 | 0 | 0 | 5001 |
| 20000 | 16/12/2006 17:24:00 | 30/12/2006 14:47:00 | 0.194 到 9.132 | 0 | 4 | 2 | 2 | 20005 |
| 50000 | 16/12/2006 17:24:00 | 20/1/2007 10:48:00 | 0.194 到 9.272 | 0 | 5 | 3 | 3 | 50006 |

N=5000 的唯一片段是 N=20000 和 N=50000 第一条片段的前 5000 点。N=20000 的前两条片段与 N=50000 的前两条完全相同。N=20000 的第三条 278 点是 N=50000 第三条 22106 点的前缀。`series_id` 保持 1、2、3。

`seed` 为 null，因为这不是随机抽样。`parser_git_commit` 为 null，因为生成这一版 manifest 时尚无 Git HEAD；这是历史 provenance，不是当前仓库状态。parser 源码 SHA256 是 `0bb242cf4d36f1049c60188c81f3325be86e9609118ac35ad22b208137dc733a`。version 由压缩包哈希前缀和 parser 配置哈希前缀组成。配置包含 schema、通道、间隔、时间格式、缺失政策、时间异常政策、请求点数、实际点数、float64、parser 源码、NumPy 1.26.4 和 Python 3.11.9。

三个 manifest 都已由 `load_store` 读入。文件哈希、聚合哈希、点数和候选数一致。第二次 prepare 三个规模都是 `status=reused`。

## 复现命令

```powershell
$env:OMP_NUM_THREADS='1'
$env:MKL_NUM_THREADS='1'
$env:OPENBLAS_NUM_THREADS='1'
$env:NUMBA_NUM_THREADS='1'
.\.venv\Scripts\python.exe scripts/fetch_gap.py --out data/raw/gap_uci
.\.venv\Scripts\python.exe scripts/prepare_data.py --dataset gap_uci --raw data/raw/gap_uci --max-points 5000 --max-points 20000 --max-points 50000 --out data/processed/gap_uci
```

`--smoke` 会在发布后取最长真实片段的前 128 点，用同一个 query 比较 canonical full-sort、exhaustive、pair、block、envelope 和 usi。本次这 128 点来自 N=50000 的第三条片段，起点是 `30/12/2006 10:10:00`。长度区间是 8 到 16，K=3。五种优化结果的完整 `Match.key` 与 canonical 一致，`smoke_mismatch=0`。`environment_certified()` 仍是 false。这不是 DATA-004 workload，也不是正式 benchmark，没有对 N=50000 做索引性能实验。

## 与论文 GAP 的差异

论文描述的是约 10M 点的 GAP。这里是 UCI 原始 household 文件的前 50000 个有效测量，并在真实缺失处拆段。不能把 C=163449 理解成复用了 SYN 数据。不能把这三个前缀写成论文实验的复现。

## Appliances 备选

主数据第一次下载成功，所以没有下载 Appliances Energy Prediction，也没有发布 `appliances_uci` store。解析器保留在 `prepare_appliances`，离线夹具检查了 `date` 格式 `%Y-%m-%d %H:%M:%S`、600 秒间隔、`Appliances` 通道、缺失拆段和 loader round-trip。它的 dataset id 不是 `gap_uci`。

如果以后主数据不可用，备选页面是 https://archive.ics.uci.edu/dataset/374/appliances-energy-prediction ，DOI 是 https://doi.org/10.24432/C5VC8G ，引用是 Candanedo, L. (2017). Appliances Energy Prediction. UCI Machine Learning Repository. 许可是 CC BY 4.0。那时应发布 N=5000、10000、19000，并且不能把它叫做 GAP。
