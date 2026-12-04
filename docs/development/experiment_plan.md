# EXP-002 实验计划

> Historical development record (November 2026). Status, plans, and paths are preserved as recorded; not current release instructions. See the [Final Report](../../report/submission/CIVET_report_final.pdf) and [current documentation index](../README.md).

本文件把 E1 实测和后续规划分开。`results/pilot/budget_plan.json` 是同一份规划的机器可读副本。按候选数做的线性外推只用于排期，不是性能结论。

正式 core 没有运行。Formal Experiment Readiness = NOT_READY。Formal Core = NOT_STARTED。下面的命令在负责人完成门槛之前不能执行，也不能把 pilot 目录改名或复制成 `results/formal`。

## E1 实测

验收运行是第二次调度。第一次调度已经成功，但 reference worker 的 RSS 摘要当时没有写入 `status.jsonl`。那四份目录保留，不作为本计划的测量来源。

| 规模 | run_id | C | 可用 RAM |
|---|---|---:|---:|
| SYN 1k | `20261128T083706Z_ec49c565_cd7b3dbc` | 31449 | 10,639,790,080 |
| GAP 1k | `20261128T083727Z_f4ec054d_055f3368` | 31449 | 10,723,627,008 |
| SYN 5k | `20261128T083749Z_e7829cf6_62d21b9b` | 163449 | 10,746,679,296 |
| GAP 5k | `20261128T083832Z_555e06f2_8e1b83ff` | 163449 | 10,858,348,544 |

四次预检都通过，所以当时结果盘剩余空间不低于 10 GiB。12 个 method worker、60 条计时查询全部 `ok`/`pass`。`exact_evaluated=C`，`pruned_total=0`，`runtime_certified_at_start=false`。五条查询只报告 min、median、max，不报告 p95。

5k 相对 1k 的候选比是 163449/31449 = 5.198。SYN exhaustive 查询中位数从 77.75 ms 到 367.43 ms，比值 4.73。这个比值只说明本机这次运行，不外推成算法复杂度。

## 规划方法

每个 method worker 的时间是 `repeats * (warmup_ms + build_ms + queries * query_median_ms)`。Reference worker 另计一次：同一次配置的 warmup，加上该配置全部查询的 reference 查询均值。JIT、加载和 worker 启动已经包含在 E1 的 warmup 与墙钟里。SYN 5k envelope 的墙钟 14.306 秒，与 warmup 2.680 + build 8.654 + 五条查询 2.959 秒一致，差约 0.02 秒。结果写盘相对这个差值可以忽略，规划里按每个 worker 0.05 秒另列，不叠加到组件和上。

E3 的 K=10 没有单独测量。生产剪枝关闭时每条成功查询仍评估全部候选，所以用 K=1 的查询时间作规划代值。K=1 复用 E2，不重复采样。不规划 K=25。

E6 的 pair、block 没有 5k 实测。pair 的构建按 E0 的实际 0 处理，查询用 exhaustive 中位数。block 的构建用 E0 的 23.9223 ms 按 C 线性放大，再乘长度范围因子。这是排期近似。

E9 对应规范 §14.2 的 EXT-001。最低验收矩阵是 rho `[0.0, 0.95]`、seeds `[101, 102, 103]`、N=5000、burn-in 256、每个 seed 10 条查询、2 repeats、K=1。2 rho × 1 seed 只作为校准，不是最终验收。查询使用独立 innovation stream，同一 seed 的各 rho 使用配对 innovations。DATA-002 里长度 17、没有 burn-in 的 AR(1) tiny fixture 不是这份扩展数据。本阶段不生成这些数据。

最低方法是 exhaustive，以及真实 Block 和 Envelope 诊断。预算允许时再加 USI。rho=0.7 是完整扩展，优先于把 50k 放进预留。下面的秒数是用 SYN 5k 的 E1 测量作代值：block 构建用 E0 的 23.9223 ms 按 C 线性放大。它们不是 AR(1) 实测。

## 先预留

正式墙钟预算 4 小时 = 14400 秒。第一批合计 1259.87 秒。

| 配置 | 约秒 | 说明 |
|---|---:|---|
| E2 SYN 5k | 178 | 实测代值 |
| E2 GAP 5k | 167 | 实测代值 |
| E3 SYN 5k，K=10 | 108 | K=1 查询时间代值 |
| E3 GAP 5k，K=10 | 106 | K=1 查询时间代值 |
| E6 SYN 5k | 121 | pair/block 为代值 |
| E6 GAP 5k | 118 | pair/block 为代值 |
| EXT-001 最低，2 rho × 3 seeds | 445 | exhaustive、block、envelope。规划代值 |
| E10，一条 GAP 查询，K=5 | 17 | 穷举核对。规划代值，不用 E2 的 K=1 充当 Top-K |

校准用的 2 rho × 1 seed 是 148.37 秒，不计入验收预留。若预算还允许 USI，六个 store 再加 214.22 秒，合计 659.35 秒。三个 rho 且包含 USI 是 989.02 秒，仍放在第一批之后、50k 之前。这些秒数按 `repeats * (warmup_ms + build_ms + queries * query_median_ms)` 从 SYN 5k 的 E1 测量代换，block 构建用 E0 的 23.9223 ms 乘 163449/692。它们是规划代值，不是 AR(1) 实测。调度器为 E6、EXT-001 最低矩阵和 E10 保留 701 秒。

E2 两个数据集合计 360 行、18 个 method worker。E3 另计 240 行、12 个 method worker。

## 预留之后

第一批之后还剩 12809.46 秒。下面这些排在 E2、E3、E6、EXT-001 最低矩阵和 E10 之后，合计 330.67 秒。

| 配置 | 约秒 | 依据 |
|---|---:|---|
| E4 SYN 1k | 21 | 1k 实测，10 条查询，2 repeats |
| E4 SYN 5k | 53 | 5k 实测。与 E2 身份和配置都相同的 repeat 可以复用，并写明原 run/build id，不算新的重复 |
| E5 GAP `[32,64]` | 51 | 与 E1 相同长度范围 |
| E5 GAP `[32,48]` | 33 | C=84337，相对 5k 的因子 0.516，只作排期 |
| E4 SYN 20k | 172 | C=658449，因子 4.028，只作排期。正式 core 和其他 P0 仍有余量时才加入 |

50k 的同样算法给出约 410 秒，C=1,648,449，因子 10.085。它不进入预留，也不占用课程报告和视频的时间。`[32,96]` 约 87 秒，属于 P1，同样不预留。

## 待运行命令

配置已经通过 `validate`。正式目录由 `formal_release_status()` 计算。当前没有 HEAD，也没有批准记录，所以上面这些命令会拒绝。不要改写入 `results/pilot` 来绕过。批准模板在 `docs/formal_release_approval.template.json`，它不是批准文件。正式墙钟记在 `results/formal/budget_ledger.json`，只有真正开始正式调度后才会出现。这次还没有正式 run。

本阶段 E0 回归是 `results/pilot/20261128T092335Z_c569dac9_605bd046`。它不替换 E1 的测量来源，也不覆盖上一份 E0 `20261128T083610Z_c569dac9_b9910d6f`。预算里的 block 构建 23.9223 ms 仍来自那份更早的 E0。

```text
python -m civet.cli bench --config configs/e2_syn_5k.json --out results/formal
python -m civet.cli bench --config configs/e2_gap_5k.json --out results/formal
python -m civet.cli bench --config configs/e3_syn_5k.json --out results/formal
python -m civet.cli bench --config configs/e3_gap_5k.json --out results/formal
python -m civet.cli bench --config configs/e4_syn_1k.json --out results/formal
python -m civet.cli bench --config configs/e4_syn_5k.json --out results/formal
```

E1 使用的调度是 `run_schedule`，顺序为 SYN 1k、GAP 1k、SYN 5k、GAP 5k，1k 的 `scale_rank=0`，5k 的 `scale_rank=1`。正式阶段也应走同一调度，使软限制能挡住更高规模。

## 负责人还需要完成的事项

- 建立一个真实 Git checkpoint，并核对 clean 或 dirty。当前没有 HEAD。
- 由组员写下真实复核记录。本文件和技术说明都不是签字。
- 项目负责人明确接受 `FUNCTIONAL_NO_PRUNING` 作为这次实验范围。
- 明确记录 Runtime Certification = PENDING，以及生产剪枝实际为零。
- 按 `docs/formal_release_checklist.md` 填写独立的批准记录，绑定已经存在的 commit、源码树、lock 和配置哈希。不要把批准文件写进它所证明的那个 commit。
