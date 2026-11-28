# 查询 workload 契约

日期：2026-11-28。这是 DATA-004 的实现契约。公共 API 仍是 `NOT_FROZEN`。规范文件没有修改。

## 暂定签名

规范中的位置参数保持为：

```text
make_queries(store, lengths, num, seed, mode) -> manifest
```

`mode` 只能是 `remolded`。记录数据身份、输出路径、查询长度和噪声还需要 keyword-only 参数，因为位置签名里没有这些字段：

```text
query_length
noise_ratio
dataset_id
source_dataset_version
source_manifest_path
source_manifest_sha256
source_processed_sha256
out_relative
root
workload_id
purpose
compatible_manifests=()
notes=""
```

这些 keyword 是暂定扩展。不要把它们写成已冻结的 API。

显式查询走 `publish_fixed_queries`，不经过候选抽样。`load_workload` 只加载已经发布的 `data/queries/<id>/workload.json`，不重新抽样。

## 抽样

正式 remolded 查询在 `LengthRange(32, 64)` 的全部合法窗口上均匀、不放回抽样。不是每条序列等概率。

每个 series、每个 length 的起点数是 `count = max(0, n - length + 1)`。rank 从 0 开始，顺序固定为 `series_id, length, start`。组按 store 中的 series 顺序，组内 length 从 lo 到 hi，组内 start 从 0 递增。一个随机整数 rank 只映射到一个 `(series_id, start, length)`。窗口不跨 series。实现只保存每组的累计计数，不构造 C 个 `CandidateID`，也不构造坐标矩阵。

主随机流是一个局部 `Generator(PCG64(master_seed))`。先用 `integers(0, total)` 抽到 `num` 个互异 rank，接受顺序就是 `query_id` 顺序。然后仍用这条主流程，按查询顺序抽取 `noise_seed = integers(0, 2**63-1, endpoint=True)`。每条查询的高斯噪声再用独立的 `Generator(PCG64(noise_seed))`。不使用 Python `hash()`。候选数小于 `num` 时抛出 `ValueError`，不补齐。

`count`、`seed`、`query_length`、长度范围、`mode` 和非有限噪声比都会拒绝。`query_length` 的允许范围是 2 到 512。`seed` 的允许范围是 0 到 `2**64-1`。

## 构造

每条正式查询：

1. 读取选定的原始 source window。
2. 记录 `source_series_id`、`source_start`、`source_length`。
3. 用已有 `scale_uniform` 按 Definition 4 缩放到 `query_length`。
4. `noise_std = noise_ratio * population_std(source_window)`。标准差来自未缩放的 source window，不是缩放后的查询。
5. `noise_std == 0` 时，查询就是缩放结果，不调用噪声生成器。常量窗口因此不会被写成带符号零的虚构噪声。
6. 否则 `query = scaled + standard_normal(query_length) * noise_std`。
7. 保存原始尺度的 float64 查询。不做全局或查询级 z-normalization。

默认 `query_length = 48`，`noise_ratio = 0.05`。`.npy` 使用 `allow_pickle=False`。

源窗口只是 provenance。它不保证 Top-1。不排除源窗口，也不排除重叠窗口。这不是时间序列预测。

`source_window_sha256` 是该窗口 float64 `tobytes()` 的 SHA256。`query_sha256` 是 `.npy` 文件字节的 SHA256。两者不是同一个对象。

## 哈希和版本

`workload_version` 是去掉 `workload_version` 和 `workload_sha256` 之后，紧凑 `sort_keys` JSON 的 SHA256 前 16 位。它在聚合哈希填入之前计算。

`workload_sha256` 是去掉 `workload_sha256` 本身之后的同一类 JSON 的完整 SHA256。它绑定查询顺序、`query_id`、文件哈希、来源身份和生成配置。

`data/queries/<id>/workload.sha256` 是整份 `workload.json` 文件字节的 SHA256，加一个换行。sidecar 现在是加载正式 workload 的必要条件。loader 核对文件字节，不在每次加载时重算噪声或重抽查询。失败不会留下一份可供 benchmark 使用的成功产物：本次调用刚创建的 manifest 和 sidecar 会在 loader 失败时删除。查询 `.npy` 可以留下，相同字节的下一次发布会复用它们。

`workload_version` 使用 manifest 里保存的生成器源码 SHA256 和 Git 字段。加载时按已存储字段重算版本，不把当前 `workload.py` 的哈希或当前 Git HEAD 写回已发布 workload。没有 Git HEAD 时 `generator_git_commit` 是 null。

## 发布

路径是项目根相对 POSIX 路径。`data`、`data/queries`、`data/processed`、`data/manifests` 以及目标文件本身如果是 symlink 或 Windows junction，则拒绝。解析后的路径必须留在项目内。

临时文件名是 `.{最终名}.{pid}.{uuid}.partial`，每个写入者不同。先写临时文件，再用 `os.link` 挂到最终名。`os.link` 不替换已有文件。若当前系统不能创建 hard link，则改用 `O_CREAT|O_EXCL` 写入最终名，并在关闭前 `flush` 和 `fsync`。这条回退路径没有 hard link 的原子可见性：最终名在写入完成前就可能被其他进程打开。因此同一目录同时只允许一个写入者。部分文件不是 workload。不使用固定的 `.tmp` 再 `replace`。

写入前先检查全部查询、manifest 和 sidecar。已有内容相同则复用。内容不同则抛出 `WorkloadConflict`，不覆盖。已发布的 SYN 和 GAP 数据文件不在这个流程里改写。

## 正式 workload

Core 从下列 5k manifest 抽样，`count=20`，`master_seed=20261125`，`query_length=48`，`noise_ratio=0.05`，`mode=remolded`：

| workload | 来源 version | processed_sha256 | workload_version | workload_sha256 | manifest 文件 SHA256 |
|---|---|---|---|---|---|
| `data/queries/syn_core` | `v1-6505ce4863da4670` | `77b69439a4e0f8425c54a918bc2be6610200b1afce174f7b3c96d5c2d80793c7` | `f247d9df0ab9dd0f` | `955c505aede8168026581dc1fba08f3a52103d8f5527c890840b8ac0985cb9ba` | `f1a68c11765bac01580b990f0a0462b6e2eaa24daf29ad32bacdf39258b49e38` |
| `data/queries/gap_core` | `9f84b46ade8a-ee70a0a047a0` | `02074dd8395eae7bd936b8e1b9f228f06dbac919c559f609480a0009a746a4e2` | `6674566daa0116e8` | `8437cdbfeca20c6008f1514e213bdd86405b9091b259efcb781cc05151a0e004` | `4846a6906b720dd17919f12e96c0ae0885aafb6f7d38c032a379eaa8df265002` |

正式核心共 40 条查询。后续算法、K 和重复次数都加载这批文件，不在算法内部重新抽样。

使用规则：

- E2：该数据集的全部 20 条。
- E3：全部 20 条，K=1 和 K=10。
- E4、E5、E6：固定前 10 条，`query_id` 1 到 10。
- E10：从已经完成的真实 Core 查询里选展示案例。

不为不同方法或不同 N 重新生成查询。检索长度区间改变时仍使用相同查询字节。`source_length` 落在新的检索区间之外仍然合法。

## 规模兼容

Core 查询来自共同的 5k 前缀。本阶段另外发布了真实的 1k store，各自有自己的 version，不借用 5k 的身份：

| dataset | N | version | processed_sha256 | manifest 文件 SHA256 | C |
|---|---:|---|---|---|---:|
| syn_rw | 1000 | `v1-dbbca89f9e3e69d0` | `48812e92286b434dbcc8e8532dc95b990169a902c480f318cff645ba290d484f` | `1034b9a5e8ab23e44f63cc0a864a83576e8e671e76dd69d660d1e7e8a95abdf5` | 31449 |
| gap_uci | 1000 | `9f84b46ade8a-a729d5208e3a` | `c89126cc9a8b683c79bf7c6e84a6bc1d42b158398eace00d4ccb41be66e8a9d4` | `b7f56b65e32a1e84a9007719777bb7a94ddaed441782eed28f97a3528debd93e` | 31449 |

已核对：SYN 1k 是 SYN 5k 的前 1000 点，5k 是 20k 的前 5000 点，20k 是 50k 的前 20000 点。GAP 1k 是 GAP 5k 的前 1000 点，5k 是 20k series 1 的前 5000 点，20k 的三条 series 分别是 50k 前三条 series 的前缀。

Core 的 20 条在 5k、20k、50k 上 `self_match_possible` 都是 true。在 1k 上 SYN 和 GAP 都只有 `query_id` 1、6、15 为 true，其余 17 条为 false，因为源窗口越过了前 1000 点。E4 使用的前 10 条里，只有 1 和 6 落在 1k 内。源窗口不在 1k 里不使查询非法。若 E4 用 5k 查询检索 1k，必须读取目标 store 上已经记录的 `self_match_possible`，不能沿用 5k 的 true。

SYN 5k 和 GAP 5k 都是一条长度为 5000 的 series，所以同一 master seed 抽到了相同的 `(series_id, start, length)`。两边的数值不同，40 条查询的文件哈希互不相交。

Pilot 从 1k manifest 抽样，所以 5 条在 1k、5k、20k、50k 上都是 true。

## Pilot 和 smoke

Pilot：`seed=20261124`，每个数据集 5 条，`query_length=48`，`noise_ratio=0.05`。

| workload | 来源 version | workload_version | workload_sha256 | manifest 文件 SHA256 |
|---|---|---|---|---|
| `data/queries/syn_pilot` | `v1-dbbca89f9e3e69d0` | `4c8c05ef4853fa07` | `80d1865191e8d50e7b6751951ac2f6e6c04b0f540cfa63b896cbe5cf4435c1e6` | `905c86001a948fa324c3155c926216bbed1a19d5dc7e64196a4ac4c93059d90a` |
| `data/queries/gap_pilot` | `9f84b46ade8a-a729d5208e3a` | `1a8ff68c877a9de1` | `b6434742fb3f35e4a98a0017d6b66f43f0acb489cfde32f8fbdc114cf84d7b0c` | `18ca1cca802200aeeb12ac537f7d770494ad8b3be6c846a56f85201ab48b261c` |

Pilot 和 Core 的主种子不同，查询文件哈希没有交集，源窗口三元组也没有交集。它们仍然来自同一条前缀序列，不是两个独立数据集。

E0 smoke 在 `data/queries/tiny_smoke`。来源是 `tiny_correctness` `v1-6317dc63da721bdc`。`workload_version=2d0b575244e8307f`，`workload_sha256=a13912a8f0f87debad86289b0cb6a2034ca09873352a38a9cd80903e703c1544`，manifest 文件 SHA256 `2edd91252d92b3aaf5d8504e8da2799e37d74f76587a6d8ab12deda4b44ecf47`。

检索子集是 series 1、4、12、13、20，合计 120 点。检索长度是 `LengthRange(3, 9)`，`m=3`。五条 `e0=true` 查询是：常量长度 4、非整除长度 5、短于候选范围的长度 2、长于候选范围的长度 16、motif 长度 8。第 6 条长度 47 只做正确性，不进入 E0 的 75 条计时记录。workload 本身不保存 ground truth。EXP-001 的 reference 只写在当次 run 目录。

EXT-001 的种子 101、102、103 留给以后。本阶段没有跑分布实验，也没有跑完整的 E8 查询长度实验。没有生成 appliances workload。

## Loader

`load_workload` 在 `resolve` 之前检查 manifest 路径、`data` 和 `data/queries` 上的 symlink 或 junction。查询路径必须正好是 `data/queries/<workload_id>/query_NNNNNN.npy`。布尔值不能冒充 `schema_version` 或 `query_count`。`source_series_id` 使用有符号 int64 范围。声明了 `source_length_range` 时，每条查询的 `source_length` 必须落在里面。`noise_std` 必须有限且不小于 0。remolded 还核对查询长度、噪声比例、种子、`PCG64`、不放回抽样和 rank 顺序。fixed 模式不允许携带 remolded 生成器配置。

兼容记录里，同一个 dataset 和 version 只能出现一次，而且 `query_id` 必须正好覆盖 `1..query_count` 各一次。`search_series_ids` 不能重复，并且必须按源 store 的顺序构成子序列。sidecar 缺失、文件哈希不符、版本不符或聚合哈希不符都拒绝。这些检查不重新生成随机查询。

源 store 上的 `self_match_possible` 必须为 true。smoke 的检索子集点数必须不超过 128。`np.load` 使用 `allow_pickle=False`。
