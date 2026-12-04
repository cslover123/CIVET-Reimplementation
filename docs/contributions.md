# Team contributions and dated implementation record

## Course contribution statement

The following responsibilities are recorded in [Final Report, §2](../report/submission/CIVET_report_final.pdf).

| Member | Responsibilities |
|---|---|
| A — Fu Xiaoting | Paper analysis, mathematical definitions, lower-bound theory and correctness review. |
| B — Jiang Zhenni | Block, envelope and USI design and implementation review. |
| C — Chen Yuwei | Retrieval and baseline algorithms, result correctness validation and test review. |
| D — Zhu Jiqing | Lead experimental evaluation: data, benchmark design/execution, scalability, ablation, AR(1) study, and interpretation. |
| E — Li Xinyang | Technical writing, report integration, presentation and deliverable checks. |

**AI assistance (as stated in the final report):** ChatGPT and Cursor supported code drafting, text composition and debugging guidance. The report attributes research decisions, experimental sanity checks, result verification and interpretation to the human team. This statement is distinct from a formal independent code/runtime certification review.

**Historical formal gate:** The November 28–29 runs were approved under `SINGLE_OWNER`; `independent_human_review=NOT_PERFORMED` at those checkpoints. No later independent certification approval is established by the supplied records. The statements below are dated development records, not a denial of the final report's team responsibilities. Do not backdate reviews or alter recorded approvals.

## 历史实现与实验记录（2026-11-26 至 2026-11-29）

下表保留当时的工作和复核状态；文档路径更新到现有目录。`results/formal` 等原始结果路径是当时的本地路径。

| 日期 | 工作 | 证据 | 人工复核 |
|---|---|---|---|
| 2026-11-26 | ENV-001：建立 Python 3.11.9 虚拟环境并记录 lock | `docs/development/progress.md` 中该阶段的命令和退出码 | 阶段验收已由负责人确认；本次没有新增审查人 |
| 2026-11-26 | API-001：实现并测试公共类型 | `src/civet/types.py`，`tests/test_types.py` | DEC-001 接受当前解释。最终冻结仍未完成，没有第二位审查人签字 |
| 2026-11-26 | PAPER-001：阅读本地论文、重算例子、核查作者仓库元数据、只读审查 API | `docs/design/math.md`，`docs/sources.md`，`docs/development/decisions.md` | 代理核查完成。第二位成员的论文复核尚未进行，不能记为已签字 |
| 2026-11-26 | MATH-001：实现 canonical distance、稳定标准化、平方距离上界和独立数值测试 | `src/civet/distance.py`，`tests/test_distance.py`，`docs/development/progress.md` | 本地测试完成。没有第二位审查人签字，也没有独立 oracle 交叉验证 |
| 2026-11-26 | DATA-001：序列 bytes 快照、metadata 顶层快照、manifest 校验和惰性候选枚举 | `src/civet/data.py`，`src/civet/types.py`，`tests/test_data.py`，`tests/test_types.py` | 本地测试完成。没有第二位审查人签字 |
| 2026-11-26 | BASELINE-001：独立 Fraction/Decimal Oracle、长度优先枚举和 canonical 对照 | `src/civet/oracle.py`，`tests/test_oracle.py` | 本地交叉验证完成。没有第二位审查人签字 |
| 2026-11-26 | BASELINE-002：有界 tile 的 canonical 穷举 Top-K、共享距离内核和局部/全局 heap | `src/civet/baseline.py`，`tests/test_baseline.py`，`docs/development/progress.md` | 本地测试和交叉验证完成。没有第二位审查人签字 |
| 2026-11-26 | UPAA-001：整数 floor 分段、保守 UPAA 区间、逐长度 QueryCache，以及 BoundBox/QueryCache bytes 快照 | `src/civet/upaa.py`，`tests/test_upaa.py`，`src/civet/types.py`，`src/civet/baseline.py`，`docs/design/math.md` | 本地 Fraction 包含和回归完成。没有第二位审查人签字 |
| 2026-11-26 | UPAA-002：向下 gap、pair/set LB²、upper_d2 与 guard 审计、fail-closed can_prune | `src/civet/bounds.py`，`tests/test_bounds.py`，`docs/validation/numerical_audit.md` | 本地 Fraction 不等式和模拟剪枝完成。没有第二位审查人签字。生产剪枝未接入 |
| 2026-11-26 | INDEX-001：W×H 非空 Block、流式 UPAA 盒子、候选恰好一次划分；并收紧 gap/can_prune 的标量定义域 | `src/civet/blocks.py`，`tests/test_blocks.py`，`src/civet/bounds.py`，`tests/test_bounds.py`，`docs/design/math.md` | 本地分区、包含和下界检查完成。没有第二位审查人签字。生产剪枝未接入 |
| 2026-11-26 | INDEX-002：Gaussian SAX、iSAX 前缀、任意宽度 invSAX；并补上 Block 入口校验和扩展 gap | `src/civet/sax.py`，`tests/test_sax.py`，`src/civet/blocks.py`，`src/civet/bounds.py`，`docs/design/sax_contract.md` | 本地断点、论文 bit 例子和包含检查完成。没有第二位审查人签字。生产剪枝未接入 |
| 2026-11-27 | INDEX-003：不重叠 Envelope、紧凑 SAX 存储、DecodedBox 和下界 | `src/civet/envelopes.py`，`tests/test_envelopes.py`，`src/civet/bounds.py`，`docs/design/envelope_contract.md` | 本地分组、包含和解码下界检查完成。没有第二位审查人签字。生产剪枝未接入 |
| 2026-11-27 | SEARCH-001：完整键 Top-K，以及 pair、block、envelope 三种 flat exact 检索 | `src/civet/search.py`，`src/civet/index.py`，`tests/test_search.py`，`docs/design/search_contract.md` | 本地 canonical 对照和条件剪枝路径完成。没有第二位审查人签字。生产认证剪枝仍关闭 |
| 2026-11-27 | INDEX-004：静态 iSAX 前缀树、保守上界前缀、Equation 22；并收紧 flat 索引的 dtype 与构建认证 | `src/civet/usi.py`，`tests/test_usi.py`，`src/civet/index.py`，`src/civet/search.py`，`docs/design/usi_contract.md` | 本地结构和 Fraction 下界检查完成。没有第二位审查人签字。该行记录的是 INDEX-004 结束时的状态；USI 搜索见下一行 |
| 2026-11-27 | SEARCH-002：可信 USIIndex、Equation 22 最小堆 seed、exact refinement；并绑定 Envelope 身份 | `src/civet/search.py`，`src/civet/index.py`，`src/civet/usi.py`，`tests/test_usi_search.py`，`docs/design/usi_search_contract.md` | 本地 canonical 对照和条件剪枝完成。没有第二位审查人签字。生产认证剪枝仍关闭 |
| 2026-11-28 | TEST-001：统一 exact 审计、下界审计、认证生命周期和运行环境探测 | `tests/test_end_to_end.py`，`tests/test_runtime_certification.py`，`docs/validation/correctness_audit.md`，`docs/validation/runtime_certification.md`，`docs/development/core_freeze_candidate.md` | 本地功能审计完成。没有第二位审查人签字。运行认证仍是 PENDING，生产剪枝仍关闭 |
| 2026-11-28 | DATA-002：PCG64 高斯随机游走、tiny fixture 和可加载 manifest | `src/civet/synthetic.py`，`scripts/generate_synthetic.py`，`tests/test_synthetic.py`，`docs/design/synthetic_data.md` | 本地生成和 loader 校验完成。没有第二位审查人签字。没有下载真实数据 |
| 2026-11-28 | DATA-003：下载 UCI household power，按缺失和时间间断拆成连续片段，发布三个前缀 | `src/civet/real_data.py`，`scripts/fetch_gap.py`，`scripts/prepare_data.py`，`tests/test_real_data.py`，`docs/design/real_data.md` | 本地下载、loader 和 128 点 exact smoke 完成。没有第二位审查人签字。不是论文 GAP 10M |
| 2026-11-28 | DATA-004：固定 Core、Pilot 和 tiny smoke 查询，以及可复用的 workload loader | `src/civet/workload.py`，`scripts/generate_queries.py`，`tests/test_workload.py`，`docs/design/workload_contract.md` | 本地生成、两次进程复现和 tiny canonical 对照完成。没有第二位审查人签字。没有运行正式 benchmark |
| 2026-11-28 | EXP-001：benchmark supervisor、worker、CLI、ground truth cache 和原始结果；并收紧 workload loader | `src/civet/bench.py`，`src/civet/bench_worker.py`，`src/civet/cli.py`，`tests/test_bench.py`，`docs/design/benchmark_contract.md`，`docs/validation/resource_monitoring.md` | 本地 E0、1k smoke 和 RSS 夹具完成。没有第二位审查人签字。没有写入 `results/formal`，生产剪枝仍关闭 |
| 2026-11-28 | EXP-002：修复 reference、部分结果、RSS 和配置审查项；完成本机 E0 回归和 E1 校准 | `src/civet/bench.py`，`src/civet/bench_worker.py`，`tests/test_bench.py`，`configs/e1_*.json`，`configs/e2_*.json`，`configs/e3_*.json`，`configs/e4_*.json`，`docs/development/experiment_plan.md`，`results/pilot/budget_plan.json` | 本地测试、E0 和四个 E1 规模完成。没有第二位审查人签字，没有负责人范围批准。正式 core 没有运行 |
| 2026-11-28 | EXP-002：收紧统计与进程清理，改为可计算的正式放行，并修正 E9/E10 计划；重跑 E0 | `src/civet/bench.py`，`src/civet/bench_worker.py`，`src/civet/cli.py`，`tests/test_bench.py`，`docs/reproducibility/formal_release_checklist.md`，`docs/reproducibility/formal_release_approval.template.json`，`docs/development/experiment_plan.md`，`results/pilot/budget_plan.json`，`results/pilot/20261128T092335Z_c569dac9_605bd046` | 本地测试和 E0 回归完成。没有第二位审查人签字，没有负责人范围批准，没有正式放行。E2 和 E3 没有运行 |
| 2026-11-28 | EXP-002：累计正式墙钟、正式身份快照，并重跑 E0；没有 commit，也没有正式实验 | `src/civet/bench.py`，`src/civet/cli.py`，`tests/test_bench.py`，`docs/reproducibility/formal_release_checklist.md`，`results/pilot/20261128T131541Z_c569dac9_ef6d54b7` | 本地测试和 E0 完成。没有 Git 身份，没有组员复核原文，没有范围接受记录。E2 和 E3 没有运行 |
| 2026-11-28 | EXP-002：单人执行模式、本地 checkpoint，以及正式 E2/E3 | `96505de01cafc7e00123e9df540972a986b4bb61`，`docs/formal_release_approval.json`，`results/formal/20261128T140209Z_8b1c2588_cd11d4bb`，`results/formal/20261128T140408Z_9e35e963_2bb7ab8d`，`results/formal/20261128T140628Z_9daf2644_7a038541`，`results/formal/20261128T140828Z_2de49a1e_2c628dfe` | 负责人确认 `FUNCTIONAL_NO_PRUNING` 和单人执行。没有独立组员复核。E2/E3 本地跑完，结果待审 |
| 2026-11-29 | E6 与 EXT-001：配对 AR(1)、离线宽度和紧致度诊断，以及正式 E6/E9 | `1634b710ff41bc549937db09b0db4c0f862c4051`，`33bdda8ee59ebefa10b6a3b140cb5bd0ee0e9e0d`，`docs/experiments/ablation_results.md`，`docs/experiments/distribution_study_results.md`，`results/formal/e6_run_index.json`，`results/formal/e9_run_index.json` | 负责人已授权本阶段本地 commit 和正式运行。没有独立组员复核。生产剪枝仍关闭 |
| 2026-11-29 | E4、E5、E10 和 EXP-004 图表 | `8a8b162826ac975579e402906cb14d152e8a6b65`，`docs/experiments/scalability_results.md`，`docs/experiments/length_range_results.md`，`docs/experiments/real_query_case.md`，`docs/final_experiment_summary.md`，`figures/` | 负责人已授权本地 commit 和正式运行。没有独立组员复核。生产剪枝仍关闭 |
| 2026-11-29 | DOC-001 至 DOC-003 初稿：README、英文报告、视频脚本；E10 重叠字段和图表边距 | `README.md`，`docs/drafts/report.md`，`docs/reproducibility/report_evidence.md`，`docs/design/architecture.svg`，`docs/drafts/video_script.md`，`docs/drafts/video_demo_steps.md`，`docs/drafts/submission_checklist.md` | 初稿。没有独立组员复核。没有录制视频，没有提交课程作业 |
| 2026-11-29 | 本地 release checkpoint：完整 pytest、smoke、数据校验和脱敏证据包 | `docs/reproducibility/release_checkpoint.md`，`CIVET_experiment_evidence.zip`，`data/processed/gap_uci/ATTRIBUTION.md` | 没有独立组员复核。没有 push，没有创建远程仓库 |
| 2026-11-29 | 正式门禁测试改为临时仓库隔离，并记录 0 failed 的完整 pytest | `b13d7fd5762976db23b2ee96aabc5af55c417117`，`tests/test_bench.py` | 没有独立组员复核。没有 push，没有重写历史，没有重跑正式实验 |

上表是历史过程记录，不包含成员贡献百分比。最终成员职责以 Final Report 第 2 节为准。
