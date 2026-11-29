# Benchmark 契约

本文件记录 EXP-001 实际实现的 harness。它不改变距离、UPAA、下界、索引或搜索的数学语义。API Freeze 仍是 `NOT_FROZEN`。

## 配置

`python -m civet.cli validate --config <path>` 只检查配置和输入身份。`python -m civet.cli bench --config <path> --out <dir>` 把一次运行写到 `<dir>/<run_id>/`。`--out` 的目录名不能是 `formal`，解析后的路径也不能同时包含 `results` 和 `formal`。

配置是严格 schema。未知字段、缺失字段、布尔值冒充的整数、以及 `enhanced_filter=true` 都拒绝。`threads` 必须是 1。`n_limit` 只能是 null，或者等于该 manifest 的 `total_points`。不能截断完整库后再沿用它的哈希。

默认索引参数是长度 `[32, 64]`、`m=W=H=8`、`ws=4`、`sax_bits=8`、`leaf_capacity=64`。默认搜索是 `max_visit=5`、`enhanced_filter=false`。E0 使用自己的 tiny 参数，不套用这组默认值。

`lengths`、`index`、`search` 使用固定字段集。未知嵌套字段拒绝。加载时构造真实的 `IndexConfig`，并对每个非 exhaustive 方法构造 `SearchConfig`。重复的 methods、K、`query_ids`、`extra_query_ids`，以及两组 id 的交集都拒绝。`query_ids` 不能为空。相对路径不能是绝对路径，也不能包含 `..`；解析后必须留在项目根内。

每次运行绑定 dataset manifest 文件 SHA256、`processed_sha256`、workload manifest 文件 SHA256、`workload_sha256`、每条 `query_id` 和 `query_sha256`，以及实际搜索 store 的指纹。指纹按序列写入 id、长度、dtype、分隔字节和值字节，避免不同记录边界拼出相同字节串。目标 dataset version 必须在 workload 兼容表里恰好出现一次。worker 启动并加载之后再次发送 `input_identity`，父进程核对 store 指纹和 manifest 哈希。

`_git_identity` 记录 HEAD、dirty 和源码树 SHA256。没有 HEAD 时 `git_commit` 为 null，`repository_status` 为 `NO_INITIAL_COMMIT`，`dirty` 为 null。有 HEAD 时 porcelain 输出决定 `DIRTY` 或 `CLEAN`。

## 方法

`exhaustive` 调用 `exhaustive_search`。`pair`、`block`、`envelope`、`usi` 调用 `build_index` 和 `exact_search`。一个 worker 只构建一次索引，然后按配置顺序跑完选定查询和 K。

`certified_pruning=true` 可以进入真实的 fail-closed 路径。harness 不修改 `environment_certified()`。当前它返回 false，所以生产剪枝状态是 `DISABLED_UNCERTIFIED_ENVIRONMENT`，成功查询的 `pruned_total` 必须是 0，`exact_evaluated` 必须等于 C。

## Ground truth

正式 canonical reference 是优化后的 `exhaustive_search`。E0 另外用独立 oracle 和 `tests/support_sort.py` 的 canonical full-sort，按 TEST-001 的逐候选契约对照完整排序，再检查请求的 K。对照使用完整候选列表。只把两边都截到 K 再比较集合，会把边界上的近并列误判成失败。

缓存 schema 是 2。旧 schema 1 文件不覆盖，也不再被新键命中。键包含 schema、`exhaustive_search` 源码指纹、`distance.py` 与 `bench_worker.py` 指纹、Python/NumPy/Numba 版本、操作系统、CPU 架构、llvmlite 与 LLVM 版本、`runtime_certified`、dataset version、dataset manifest SHA256、`processed_sha256`、搜索 store 指纹、`query_sha256`、长度范围、K 和排序策略。距离用 `float.hex` 保存。

读取时同时核对内部键、文件名摘要和请求身份。C 由当前 store 和 `LengthRange` 独立计算，不采用缓存自报的 C。`k`、C、`series_id`、`start`、`length` 必须是真正的 `int`，布尔、浮点和字符串都拒绝。距离必须有限且非负。完整键严格升序且身份唯一。行数必须是 `min(stored_k, C)`。更大 K 的缓存先完整校验，再取前缀。生成结果还检查 `is_exact`、CP-003、候选身份和结果数。损坏或身份不符时拒绝，不覆盖旧文件。

reference 计算在独立的受监督 worker 里调用真实 `exhaustive_search`。同一个 worker 可以为同一配置的多个缺失查询生成 reference。`diagnostics.csv` 记录 `reference_ms`、缓存命中、worker PID、状态和 RSS。reference 的加载、warmup 和评分不进入方法 `query_ms`。它服从 60 秒查询、1200 秒 worker 和同一套内存限制。E0 的 Fraction/Decimal 全排序只在搜索 store 不超过 128 点时运行。

## 计时

每个 method、config、workload、repeat 启动一个新 worker。启动前四个线程变量都是 1，worker 检查 `numba.get_num_threads()==1`。计时使用 `time.perf_counter_ns`。

分开记录 import 所在的启动、数据加载、独立小 fixture 的 JIT、构建和每条 inclusive `query_ms`。JIT fixture 使用另一条序列，不提前构建正式索引。构建时间包含特征、分组、排序、SAX、树和临时对象释放。baseline 的 `build_ms` 是定义上的 0。pair 记录实际构建成本。查询时间包含正式搜索入口里的缩放、归一化、缓存、heap、下界、校验和结果构造。正确性核对、CSV 和 reference 生成不计入 `query_ms`。`prepare_query_ms` 和 `search_ms` 留空，因为当前入口没有把它们分开。

repeat 按方法列表轮换。本阶段不聚合正式统计。

## 原始结果

目录包含 `config.json`、`environment.json`、`manifest.json`、`builds.csv`、`queries.csv`、`matches.csv`、`diagnostics.csv`、`status.jsonl`，以及 `summary.csv` 和 `reference/`。`run_id`、`attempt_id`、`build_id` 都不复用旧目录。

没有索引层时，B、E、V 和 exhaustive 的 `index_bytes` 留空。pair 的 `index_bytes` 是实际 0。USI 的 `index_bytes` 使用 `numeric_nbytes`，共享的 envelope 表只计一次。失败查询不填写伪造的 `SearchStats`。状态只用 `ok`、`error`、`timeout`、`oom_guard`、`skipped`。`correctness_status` 只用 `pass`、`fail`、`not_verified`。

`query_end` 到达时立即核对预期 `query_id`、K、完整 `Match.key` 和 CP-003，并写入 `queries.csv`、`matches.csv` 和 `result_verified`。正确性失败终止该 worker 和后续调度。每个计划查询恰好一个终态。构建成功而后查询失败时，构建行保持 `ok`，`worker_status` 另记最终状态。`worker_done` 本身不是成功：还要退出码 0、查询集合完整、没有重复终态、进程已退出且没有遗留子进程。协议错误和写文件错误都进入 `finally`，父进程会终止仍活着的 worker。

## 正式结果发布前置条件

写入 `results/formal` 之前需要同时满足：

- harness 的 P0 修复和测试通过，E0 回归通过，两个数据集的 E1 5k 校准通过。这只满足测量前提。
- 有稳定 Git checkpoint，并核对 clean 或 dirty。当前没有 HEAD，源码树哈希不是 commit。
- 组员复核完成。当前 Human Review 是 PENDING，API Freeze 是 `NOT_FROZEN`。
- 项目负责人明确接受 `FUNCTIONAL_NO_PRUNING` 作为本次实验范围。当前没有这份接受记录。
- 结果明确声明 Runtime Certification = PENDING，生产剪枝实际为零。

`formal_release_status()` 根据 Git、源码树、lock、配置哈希和 `docs/formal_release_approval.json` 计算。模板和测试夹具不能打开本仓库的正式目录。当前没有 HEAD，也没有批准记录，所以结果仍是 `ready=false`。EXP-002 的 pilot 写在 `results/pilot`。正式 core 是 `NOT_STARTED`。正式实验准备状态不是 READY。
