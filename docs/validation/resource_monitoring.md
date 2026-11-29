# 资源监控

Supervisor 在 worker 外面计时和采样。它不用 Python 超时去打断 Numba。Windows 上使用 `subprocess`，worker 有 `if __name__ == "__main__"` 保护。

## 进程

父进程记录启动器 PID。`worker_hello` 由实际执行算法的 Python 进程报告 `os.getpid()` 和父 PID。监控对象是启动器、hello PID、worker 声明的子进程，以及它们的递归子进程。PID 去重。venv 里的 `python.exe` 启动器本身只有数 MiB，算法 RSS 在 hello PID 上。

同一台机器一次只跑一个 benchmark worker。父进程不并行执行不同方法。stdout 是一行一个 JSON。stderr 由单独线程排空。任务参数放在文件里，不通过大块 stdin 传递。

## RSS

每 50ms 用 psutil 采样一次。进程树 RSS 是各进程 RSS 之和，可能把共享页算多次。它是 sampled peak，不是操作系统保证的生命周期精确峰值。短于采样间隔的阶段可以没有样本，对应 CSV 字段留空，不写成 0。查询窗口内没有样本时，`peak_rss_bytes` 是 null，不借用后续 `between_queries` 的样本。PID 列表为空时不记一条 RSS 为 0 的成功样本。`psutil` 在遍历或读取时抛出的错误计入 `sample_failures`，不能吞掉后仍报告 0。摘要记录实际 phase、采样数、失败数、间隔中位数、PID 和进程创建时间，以及 worker 整体 `rss_worker_peak`。跨阶段不补值。

2026-11-28 的核对见 `results/audit/rss_control.json` 和 `results/audit/rss_verification.json`。

- 不分配额外字节的 hold，构建阶段 7 次采样都是 104,751,104 字节。分配并触碰 32 MiB 后，同一阶段峰值是 138,108,928 字节。差值 33,357,824 字节，约 31.81 MiB。hello PID 的父 PID 就是启动器 PID。
- 子进程夹具报告的 child PID 出现在进程树样本里，树 RSS 从约 18 MiB 升到约 153 MiB。
- `rss_hard=1` 触发 `oom_guard`，已知子进程退出后 leftovers 为空。`rss_soft=1` 只标记软限制；`run_job_list` 随后跳过更高 `scale_rank` 的任务。
- query、build、worker 三类超时分别得到 `query_timeout`、`build_timeout`、`worker_timeout`。worker 心跳不能延长父进程的 monotonic deadline。终止后最多等 3 秒，再 kill。crash 夹具的退出码是 3，此前写入的文件仍在。

这些数字来自低阈值和小型夹具，不是 4–6 GiB 的真实分配。EXP-001 当时报告采样失败数是 0。因此当时把 `RSS_MEASUREMENT_UNVERIFIED` 改为已在这台 Windows 机器上核对。它仍不是正式实验的内存上界证明。

EXP-002 在计入 `psutil` 错误之后重新跑了同一夹具，结果在 `results/audit/rss_exp002.json`。

- 0 字节 hold 的构建阶段 7 次采样都是 105,119,744 字节，`sample_failures=4`。
- 32 MiB hold 的构建阶段 6 次采样都是 138,334,208 字节，`sample_failures=2`。差值 33,214,464 字节，约 31.68 MiB。
- child PID 29228 出现在进程树中。该次 `sample_failures=8`，leftovers 为空。
- 失败数不再被报成 0。它们来自进程树遍历中的 `psutil.Error`，不影响上面这组已经成功读到的构建阶段样本。

来源窗口的 `source_window_present` 同时要求坐标和窗口字节 SHA256 一致。`eligible` 还要求本次长度范围，并且序列属于实际搜索子集。

## 预算

| 限制 | 数值 |
|---|---:|
| 开始运行前可用 RAM | ≥8 GiB |
| RSS 软限制 | 4 GiB |
| RSS 硬限制 | 6 GiB |
| 可用 RAM 软限制 | 4 GiB |
| 可用 RAM 硬限制 | 3 GiB |
| 单查询 timeout | 60 秒 |
| 构建 timeout | 300 秒 |
| 单 worker timeout | 1200 秒 |
| P0 candidate cap | 2,000,000 |
| 磁盘剩余 | ≥10 GiB |

每个 worker 启动前重新检查可用内存和结果所在磁盘。同一时刻只有一个实际 benchmark worker。软限制进入 `run_schedule`：触发后不再提高 `scale_rank`，同一 rank 可以继续。硬限制、遗留进程或正确性失败停止后续配置。预检失败时状态是 `skipped`，不写伪造的查询行。
