# CIVET Paper Replication — Project Specification, Implementation Plan and Experimental Protocol

> Historical development record (November 2026). Status, plans, and paths are preserved as recorded; not current release instructions. See the [Final Report](../../report/submission/CIVET_report_final.pdf) and [current documentation index](../README.md).

> Storing and Retrieving Data · Track 2 · v1.0 · 2026-11-25
>
> **Correctness First, Reproducibility Second, Performance Third, Novelty Fourth.**

本文件是项目根目录的唯一技术规范（canonical specification）。保留文件名 `CIVET_PROJECT_SPEC.md`；下文的 PROJECT_SPEC 均指它，不要建立两个互相冲突的规范。面向 4 人默认团队、5 天可交付 + 1 天缓冲。所有待开发路径、接口、配置和 CLI 均为规划契约，不代表已经存在或运行成功。本文不是源代码、实验报告或已完成复现证明。

证据标识：**[P]** 原论文已核对；**[V]** 外部资源页面/文件已读取；**[D]** 本项目明确设计决策；**[H]** 待实验检验的研究假设；**[U]** 未核实或论文未规定。公式旁的编号均指 [R1] 原论文，标记为「项目推导」者不属于论文公式。章节引用 `§7` 等指本文，`Paper §` 指原论文。任何改变数学契约的 PR 先更新 `docs/decisions.md` 并由人工批准。

## 1. Executive Summary

**选定路线：Python-first hybrid（Option C，Python + Numba CPU），不使用 C++ 扩展、不依赖 GPU。** Python 负责配置、索引组织、堆与实验；NumPy 管理紧凑数组；Numba 单线程编译距离、UPAA/Block、候选扫描热点。Day 1 保留独立纯 Python/NumPy oracle；正式 baseline 使用同一个优化等级的 Numba 距离内核。Windows 原生为主，WSL2 非前置条件。

**目标复现**：ED 版本的 Uniform Scaling Distance with Norm → UPAA → 相邻 Block → invSAX 排序 → Envelope → 静态 iSAX 风格 USI 层级索引 → Algorithm 1 的 best-first seed + exact refinement → 确定性 Top-1/Top-K。目标不是逐行复制 C++ 工程；动态插入、磁盘布局、原作者快速 Block 构建器及全部对比算法不在必做范围。Algorithm 2 是 P1（不是论文的可有可无贡献，而是本次时间预算的选择）。

**最低版本**：两阶段紧凑分组、invSAX 排序、SAX Envelope 下界、扁平精确检索与穷举一致；若树未完成，报告必须命名为 *CIVET-inspired compact envelope replication (no USI tree)*，不得冒称完整 CIVET。Day 3 决定降级，Day 4 冻结核心。最低版应包括真实数据、合成数据、索引空间和性能实验、一个独立研究分析及完整课程材料。没有任何性能倍数承诺。

**唯一自主扩展**：Data-Distribution-Aware Pruning Analysis，控制候选序列的自相关/结构，检验分组包络宽度、下界紧致性、剪枝率与延迟关系（§14）。属于独立实验研究，不称新算法；不改变距离或剪枝逻辑。

**真实数据主线**：UCI household power `Global_active_power`（GAP 来源候选，缩小规模，非作者原始 10M 文件），提前下载；SYN 随机游走 + 小型合成验证；金融数据仅附录可选。正式实验 5k/20k/50k 点起步、长度 [32,64]、m=8、K=1/10，先 pilot 后扩展；所有数量为规划而非测量。单进程 RSS 软限 4 GiB、硬限 6 GiB；可用 RAM 不足时降低规模。

## 2. Project Background and Objectives

[P] Xiong, Zhang, Wang, He, Wang & Wang, *CIVET: Exploring Compact Index for Variable-Length Subsequence Matching on Time Series*, PVLDB 17(9), 2123–2135 (2024), DOI 10.14778/3665844.3665845。论文研究的是在一个长序列的所有合法起点和长度范围上，按缩放且标准化的距离找最近邻，不是时间序列分类、motif discovery、预测或交易回测。固定长度只是长度范围退化为一个值。全局时间尺度改变不同于 DTW 局部对齐；即使形状相似，普通固定窗口特征可能维度不一致。

[D] 多条独立序列是我们对原单序列问题的自然扩展：候选为各序列合法窗口的并集，禁止跨资产/缺失区间/独立记录的窗口。仅在明确标注 paper-style concatenation 的额外实验中允许复刻作者拼接方式（本期不做）。

优先级：课程交付 → 原论文核心 → 精确性 → 公平实验 → 工程可复现 → 独立实验 → 未来金融应用。科研结论必须由实际数据决定，即使无加速或假设不成立也如实报告。

## 3. Course Deliverables and Requirements

根据用户提供的课程说明，选择 Track 2，4–6 人，原创代码和报告、规范引用外部资源。

| 评分 | 必须提交 | 执行任务 | 验收证据 |
|---|---|---|---|
| Source Code 30% | 独立算法、数据/脚本、正确性测试、评估代码、GitHub、README | ENV-001 至 EXP-004、DOC-001 | clean checkout 安装；pytest；smoke run；固定 commit/tag；可访问仓库 |
| Video 20% | 5–8 分钟英文视频，背景、算法、实现、验证、结果、研究扩展 | DOC-003 | 视频时长实际检查；匿名窗口验证链接；报告包含链接 |
| Written Report 50% | 英文 PDF `XXXX-report.pdf`，XXXX 由组员核对课程编号 | DOC-002、DOC-004 | §21 九个要求全部覆盖；图表可追溯；PDF可读；提交权限正确 |

报告九项：Group Information（每位成员姓名、本科专业）、Contribution Statement（实际贡献）、Project Overview、Technical Design、Algorithm/System Implementation、Evaluation and Results、Challenges and Lessons Learned、References、Links to Deliverables。不得预造成员姓名、比例、GitHub URL、视频链接、截止日期或实验数字。课程 AI 政策未提供：Day 1 向老师确认允许的 AI 辅助与披露方式，全员能独立解释代码和论文；保留实际开发贡献及引用。迟交处罚按课程政策，不用 Day 6 赌截止时间。

## 4. Research Questions

| ID | Question | 判定依据 |
|---|---|---|
| RQ1 | 是否能准确复现 Definition 4–8 及无遗漏 Top-K？ | 独立 oracle、随机/对抗测试，ID 和距离均一致 |
| RQ2 | UPAA、Block、Envelope、层级剪枝分别减少哪些成本？ | 同距离内核和候选集合的消融，空间/时间/候选计数 |
| RQ3 | 增大数据规模、长度范围、K 后如何变化？ | 单因素矩阵、构建/查询成本及摊销 |
| RQ4 | 在固定参数和长度下，序列结构是否影响包络宽度及 pruning？ | §14 配对随机种子实验；支持或反驳 H1–H3 |

## 5. Paper Analysis and Technical Contributions

### 5.1 Source verification ledger（先读此处）

| 来源 | 核验状态 | 已核对内容 / 限制 |
|---|---|---|
| [R1] 上传 `CIVET.pdf`，13 页 | [P] 本地读取全文并与在线 PDF 内容交叉检查，关键公式页视觉核对 | 文件 SHA256 `8da6722b7d802cdbf4063f4e7aa0d1c94b8949e9ca0783f72ebc53bda0880668`；在线和本地未做二进制等同性比对；论文 CC BY-NC-ND 4.0 |
| [R2] `https://github.com/CIVET-TS/CIVET` | [V] 直接访问返回 404 | 不能区分删除、私有、重命名等原因，不推断不存在 |
| [R3] `https://github.com/hrxiong/CIVET` | [V/U] GitHub 搜索索引显示仓库；直接页面超时、tree 受限 | raw `main/README.md`、`main/LICENSE`、`main/test.sh` 可读；完整源码、commit SHA、依赖树和数据文件未获取；本地 git DNS 失败；raw `main/CMakeLists.txt` 返回 404，不能证明仓库没有构建文件 |
| [R3a] raw README | [V] | 指示 `cmake .`、`make`、`sh test.sh`；没有足够依赖/平台说明 |
| [R3b] raw LICENSE | [V] | GNU GPL version 2 文本，是否 each file 有 or-later 声明未核实；不假设可闭源复制 |
| [R3c] raw test.sh | [V] | 调用 `USIndex` 做 convert-data、构建与 use-index；指向 `data/sample_data/{query,data}`；路径占位符；minl=256,maxl=512,W=26,H=26,window_size=20；含删除索引目录操作，不直接运行。与论文默认 H=16、ws=32 不一致，不能据此推断内部算法 |
| [R4–R8] 数据来源 | [V/U] | 数据目录/许可证核对情况见 §15；未实际下载全量文件或运行作者代码 |

Day 1 由 A 在可联网机器尝试 `git ls-remote` 和 clone 备选仓库到**项目仓库外**，记录 SHA、`git ls-files`、构建配置、license headers、数据格式、实际运行日志；核查距离/标准差、SAX cardinality、Block builder、USI 和 Algorithm 2。禁止把作者实现直接导入或逐行翻译。不能访问时，记录失败并以论文为准继续，不阻塞 P0。引用公开许可证不是免除课程原创性要求。论文 PDF 可在成员本地保留 `references/CIVET.pdf`，公开仓库原则上放 DOI 和笔记，不分发改编 PDF。外部代码和库记录 `docs/sources.md`。

### 5.2 Technical decomposition

[P] Paper §2 定义候选空间、ED、cDTW、Uniform Scaling、Z-Normalization 和长度归一化；固定长度检索漏掉全局时间缩放形状。§2.2 回顾 PAA、SAX、iSAX，并非 CIVET 发明。§3 UPAA 把每条序列分成相同数量 m 个连续段，段长最多相差 1；不同长度的系数维度一致，不保证任意缩放的 UPAA 完全相同。下界仍要求先把 Q 缩放至候选长度，并非直接比较原 Q 的 UPAA 和 S。§3.2 将各可能长度的特征包成区间，避免每个长度单独访问索引。

[P] §4.1 在 (start,length) 网格分不重叠的 W×H 矩形，只保存摘要和原始数据定位；§4.2 把相似但不相邻的 Block 用扩展 invSAX 排序、固定窗口 ws 分组为 Envelope；§4.3 基于 iSAX 建树，按 SAX(L^E) 路由、沿路径维护上界，叶保存 Envelope SAX 和 Block pointers。论文 §5 Algorithm 1 的参数中称 USI（本文称 USI/CIVET index，不自行扩写 USI 缩写）。原始数据不在每个节点重复保存。缓冲分批排序和 compact grouping 是空间与局部性权衡；较大的 W/H/ws 减少摘要数量，可能扩大包络并削弱剪枝；m 增加表达力也增加计算与空间。论文沿用 ULISSE [25] 的高效 Block 构建技术，非本文穷举构建器可直接声称同样复杂度。

[P] §5.1 基于 Eq.15/22 的 SAX/iSAX 区间下界剪节点和 Envelope；§5.2 Algorithm 1 用 min-heap 按下界访问叶形成种子结果（maxVisit 限制近似阶段），随后顺序检查 Envelope 以得到精确结果，若已证明剩余节点不可能更优可提前返回；§5.3 Algorithm 2（`checkEnvEnhanced`）用同一起点不同长度的均值/标准差极值构造点级包络和 LB_s，减少精确计算；online normalization 继承 UCR [30]。Start-position-level filtering 是我们对 §5.3 的描述，不是论文正式命名。§5.4 用 LB_Keogh 式包络扩展 cDTW，重新构造 query bounds；P2。§5.5 原 CIVET 不支持约束归一化匹配、非归一化或任意语义检索；不能把本期索引称为完整金融检索系统。

### 5.3 Paper-to-Implementation Mapping

| Paper section / pages | Reference | Technical meaning | Module / task | Priority | Verification |
|---|---|---|---|---|---|
| §2.1 pp.2124–25 | Def.1,4,5,6; Problem 1 | ED、离散缩放、z norm、长度归一化、Top-K | distance, oracle / MATH-001, BASELINE-001 | P0 | 手算、独立参考 |
| §2.1 p.2125 | Def.2,3 | constrained DTW | future/dtw / OPT-001 | P2 | 小型 DP oracle |
| §2.2 p.2125 | Prop.1 Eq.1 | 等长 PAA 回顾，非 UPAA | docs/math.md | P0 阅读 | 解释非整除反例 |
| §3.1 p.2126 | Def.7,8, Thm.1 Eq.2–5, Fig.3 | 整数分段，Jensen/Cauchy 下界 | upaa / UPAA-001 | P0 | 非整除、随机不等式 |
| §3.2 pp.2126–27 | Eq.6–9, Thm.2 | 集合 box 下界（未做长度归一化的 ED） | bounds / UPAA-002 | P0 | 每个成员覆盖 |
| §4.1 p.2127 | Def.9 Eq.10–11, Fig.4a | 矩形分组 | blocks / INDEX-001 | P0 | exact partition |
| §4.2.1 pp.2127–28 | Eq.12, invSAX^B | interleave lower/upper SAX bits | sax / INDEX-002 | P0 | 两个论文 bit 例子 |
| §4.2.2 p.2128 | Def.10 Eq.13, Fig.4b | 排序后每 ws 块分组 | envelopes / INDEX-003 | P0 | min/max containment |
| §4.3 p.2128 | Fig.4c | iSAX tree routing, upper bound maintenance | usi / INDEX-004 | P0 目标，最低版免树 | 父子覆盖、相同 code 溢出 |
| §5.1 pp.2128–29 | Eq.14–21, Thm.3 | query box、SAX envelope bound、eta | bounds / UPAA-002, INDEX-003 | P0 | 每窗口 D 不小于 LB |
| §5.1 p.2129 | Eq.22 | iSAX node bound | usi / INDEX-004 | P0 目标 | descendants 全检 |
| §5.2 pp.2129–30 | Algorithm 1 lines 1–20 | 近似种子 + 精确 refinement | search / SEARCH-001–002 | P0 | 各 maxVisit exact ID 一致 |
| §5.3 p.2130 | Eq.23–26, Thm.4, Algorithm 2 | 同起点扫描过滤、online stats | filtering / FILTER-001 | P1 | 四角、零方差回退 |
| §5.4 p.2131 | Eq.27–29 | cDTW query envelopes | future/dtw / OPT-001 | P2 | DP 对比、下界重新证明 |
| §6.1–6.4 pp.2131–34 | Fig.5–12, Table 2 | 默认参数、ED/DTW、Top-K、近似 recall、scale | experiments / EXP-001–004 | P0/P1 | 实测 raw 数据及配置 |
| §7–8 p.2134 | related work, conclusion | prior work 与边界 | docs/report | P0 | 引用并区分贡献 |

### 5.4 Known ambiguities and resolution log (ADR seeds)

| ID | 论文细节/问题 | 项目决定 [D] |
|---|---|---|
| A01 | Def.5 未明确 ddof、常量、非有限值 | population std (ddof=0)，常量全零的显式扩展，非有限输入拒绝；§7 |
| A02 | Def.8 印刷末项 μ_k，实际规定 m 维 | 固定 m；m≤l_min |
| A03 | Eq.6–11 没有每处标帽，Eq.14 和 Def.6 要求归一化 | 原始 UPAA 是一般函数；索引实际全部使用 Z-normalized candidate；禁止 raw bounds 对 normalized distance |
| A04 | §5.2 prose 写 descending 但 Algorithm 1 注释 min-heap 且取 closest | 使用 min-heap；`>=` 改严格 `>` 支持确定性 tie；Algorithm 2 的 `bsf` 对应 KThBsf |
| A05 | Algorithm 1 近似阶段已检查的 Envelope 在顺序阶段可能重复 | visited/processed 标记，拒绝重复候选；内存版不宣称只扫描磁盘一次 |
| A06 | SAX 断点 cardinality、节点分裂选择、容量未给出完整工程细节 | 标准正态分位点、8 bits max、静态 prefix split，§8；保留为可解释的 USI-style reimplementation，不声称 byte-identical |
| A07 | §4.3 复杂度采用原 ULISSE 高效 Block 构建、M 不含 +1 | 实现按真实候选 C 计，独立报告；§7.9 |
| A08 | §6.1 GAP/CAP/SYN 10M，但公开 GAP 原始源约 2.075M；具体扩展、通道未给 | 不复制/插值扩增假冒原文件；用 GAP-source subset 命名 |
| A09 | §6.1.3 默认 W、ws 可能非整数；脚本不同 | 本地参数显式整数，纸面默认仅作对照；§16 |
| A10 | §5.4 DTW 的 Def.3 arg min 表达及 path 重复步等不完整 | P0 不实现 DTW；P2 用 min cost（不是 argmin path）、合法 DP 步、单独验证 |
| A11 | 论文未规定固定精度、重叠窗口排除、K>C | 本项目允许重叠及 self-match，确定性 ID，K>C 返回全体；实验查询单独记录 self-match |

## 6. Replication Scope and Priorities

| Priority | In scope | Stop rule |
|---|---|---|
| P0 Mandatory | 数据、独立 oracle、优化穷举、Def.4–8、UPAA pair/set LB、Block、invSAX、Envelope、SAX 下界、flat exact、USI 静态树目标、Top-K、正确性、真实/合成 benchmark、RQ4 最小分析、交付 | tree 未过 Day3 gate 就标为 simplified；其余保持 |
| P1 | Algorithm 2、online stats、额外消融、索引字节统计细化、完整 RQ4 多 seed 分析 | 仅在 P0 正确且冻结后开启；空间和基本计数属于 P0 |
| P2 | cDTW、独立 approximate API、磁盘 I/O、持久化索引、并行、多金融数据、交互 UI | 默认不做；仅 Day6 且已完成提交 |
| Out of Scope | 全量十亿点、完全复刻 UCR/ULISSE、数据库服务、Web 前端、深度学习、预测/回测、GPU、复杂并发与云集群 | 不启动 |

三层交付名称：MVR = CIVET-inspired compact envelope replication；Target = CIVET core ED reimplementation (static USI-style index, in-memory, no claim of complete paper reproduction)；Stretch = Target + enhanced scanning (Algorithm 2) + 可选结果。若没有 invSAX 或分组，属于未完成核心，而不是最低版通过；若课程老师要求完整 USI，降级须取得同意并清楚披露。

## 7. Mathematical Specification

### 7.1 Notation and domain

| Symbol | Meaning | Code |
|---|---|---|
| T, T_a, N_a, N | 一条/第 a 条时间序列、长度、总点数 | SeriesStore / values, n_total |
| Q, n_q | 原始 query 及长度 | q, q.size |
| S=T_{i,l}, l | 候选及长度 | CandidateID(series_id,start,length) |
| l_min,l_max,R | 闭区间、R=l_max-l_min+1 | LengthRange(lo,hi) |
| p,Q^p | 缩放目标长度及缩放 query | scale_uniform(q,p) |
| μ_S,σ_S, hat S | population mean/std、z normalized vector | normalize(x) |
| m,r_j,d_j | 固定段数、分界、段长 | segments, edges, widths |
| u(S), μ_j(S) | UPAA(S) 及段均值 | upaa(x,m) |
| D_ed,D_dtw,D_usn | ED、cDTW、统一缩放归一距离 | distance_ed (D_usn) |
| W,H,ws | 起点步长、长度步长、每 Envelope 块数 | start_step,length_step,envelope_size |
| B,E,N_node | Block、Envelope、树节点（与 N 点数区分） | BlockTable, EnvelopeTable, USINode |
| L^X,U^X | UPAA box 下/上界，X 为 B/E/Q/node | lower,upper |
| β_L,β_U,b | SAX/iSAX 断点与 bit cardinality exponent | decode_interval, sax_bits |
| η,η' | 长度修正系数 | eta(min_length,m) |
| C,B_count,E_count,V | 合法候选、块、包络、节点个数 | counters |
| K,τ | 结果数量、当前第 K 名距离 | k, kth_distance |
| l^Q,u^Q,l^S,u^S | Algorithm 2 点级包络，不是 UPAA | point_boxes |
| α,c | start filter pruning ratio、DTW window | filter_ratio, warping_radius |

[D] 输入为只读一维 C-contiguous `float64`，有限、非空、固定采样间隔（交易日视作离散交易时间）；`2 ≤ lo ≤ hi ≤ 512`（P0 安全规模上限，可经 ADR 扩大），`1 ≤ m ≤ lo`，`n_q≥2` 且 ≤ 4096，K≥1，W,H,ws 正整数，series_id 为稳定 int64。数据可短于 lo，候选数为 0。每候选 `0≤start≤N_a-l`。纸面 1-based 转代码 0-based；切片 `T[start:start+l]`。API 不允许 NaN/inf，预处理可拆成连续段；拒绝无效参数，不静默截断。索引配置固定长度范围和 m；改变范围必须重新构建或显式过滤（P0 重建）。

### 7.2 Uniform Scaling & exact distance [P: Paper Def.1,4–6]

设 n=|Q|，目标 p：

$$q_i^p=q_{\lceil in/p\rceil},\quad i=1,\ldots,p.$$

代码：`idx=((arange(p,dtype=int64)+1)*n+p-1)//p-1`。使用整数避免浮点 ceil 边界；不插值，不对 S 缩放。手算 `Q=[0,10,20]` → p=5 `[0,10,10,20,20]`，p=2 `[10,20]`，p=3 原样。缩短不是平均池化，也不是 `floor(j*n/p)`。

$$\mu_X=\frac1l\sum_{i=1}^{l}x_i,\qquad \sigma_X=\sqrt{\frac1l\sum_i(x_i-\mu_X)^2},\qquad \hat x_i=(x_i-\mu_X)/\sigma_X.$$

$$D_{ed}(A,B)=\sqrt{\sum_i(a_i-b_i)^2},\qquad D_{usn}^{ed}(Q,S)=\frac{D_{ed}(\widehat{Q^{|S|}},\hat S)}{\sqrt{|S|}}=\sqrt{\frac1{|S|}\sum_i(\widehat{Q^{|S|}}_i-\hat s_i)^2}.$$

必须 **scale Q first → normalize scaled Q; normalize S independently → ED / sqrt(l)**。标准化前的查询缓存不允许替代每长度归一化。距离通常非对称，因为只缩放 Q。对非恒定 population-z 向量，实数下距离在 [0,2]（不硬 clamp 距离以掩盖 bug）。同一正仿射变换应保持形状距离；负尺度翻转不等价。例 `Q=[1,2]`, `S=[4,4,7,7]` → 0；逆序 `[7,7,4,4]` → 2。`Q=[0,1,2]`, p=2 可检验缩放后均值。Def.6 的 sqrt(l) 不能漏掉，也不能除以 l 或 m。

### 7.3 Numerical policy (project extension)

原论文未定义零方差。我们采用常量（所有输入值完全相等，包括 ±0）映射为全零向量，常量-非恒定距离理论上为 1、常量-常量为 0；并列规则见 §7.7。近常量不随意判零。对非恒定值，使用 `frexp/ldexp` 的 2 的幂缩放（按当前窗口 maxabs；先缩放再中心化以防溢出），从缩放值减第一个值，再对差分做 two-pass mean + centered norm；必要时对差分再次按最大绝对值缩放以避免平方下溢；若仍无法产生有限非零 norm 或出现不可解释精度异常，**raise NumericalError**，整个 query/build 标记失败，绝不跳过候选。独立 oracle 可使用 `decimal`/`math.fsum`、高精度测试，不能与优化 kernel 共用缩放索引公式。近常量、极大极小（如 1e300、1e-300、相邻 representable floats）单独测试；输入已经量化丢失的差异不可恢复，记录 float64 输入语义。

[D] Exact 指对定义明确的候选空间不使用近似停止，且对于实际浮点距离实现严格无遗漏；不声称任意实数无限精度。统一 canonical normalization/ED 内核供正式 baseline 与所有索引方法使用，运算顺序固定、Numba `fastmath=False`、single-thread；不对 tie 做任意 epsilon 合并。Oracle 比较距离使用 `atol=1e-10, rtol=1e-10`（测试阈值，不是剪枝证明）；当独立 oracle 与 canonical 排序因近并列差异发生冲突，记录高精度距离、重算并保留 canonical 排序测试，不能以容差掩盖缺候选。

**可审计的剪枝数值契约：** 数学证明是实数下界；浮点剪枝必须对 canonical z 向量的精确实数距离提供保守下界。P0 采用保守区间（不只依赖 `isclose`）：

1. 给每个由 canonical `normalize` 得到的有限 float64 系数视为精确浮点输入。段均值以定向 `nextafter(sum_lo+x,-inf)` / `nextafter(sum_hi+x,+inf)` 每步累加，再向外舍入除以段长，得到 `upaa_lo, upaa_hi`。Block/Envelope 取 min of lo/max of hi；query box 相同。用 `math.nextafter`/`np.nextafter` 的编译支持做 ENV smoke。普通 `upaa()` 点值供表示和审计，**实际剪枝使用区间**。输入范围或区间异常返回 bound=0 并计数。SAX breakpoints 必须包含存储的区间，不近似截断。
2. 统一在平方距离域 `LB2` 计算：gap 用向下舍入的减法并截到 ≥0，平方、求和、系数乘法和除法均向下舍入；对 `floor(l/m)/l`、`eta/m` 用整数分子分母直接向下除。`max(0,nextafter(x,-inf))` 处理正数下溢。保守 LB² 对 float z 向量的实数 D² 成立。仅显示时 sqrt；访问排序可用 LB²。
3. canonical 距离函数返回普通 deterministic D 和 `upper_d2`（对已计算 z 差值做向上舍入绝对值上界、平方、累加、除法），用于当前结果的上界。不必为所有候选重复上界计算：仅入堆时由相同 z 向量计算。τ_upper² = 当前 K 个候选的最大 upper_d2，再加下面 canonical rounding 安全间隙。堆未满时 +inf。为了保证对普通浮点排序，canonical D 的误差也需被包住：对标准 IEEE-754 round-to-nearest、长度 ≤512、|z|≤32 的直接平方和 / l / sqrt，保守使用 `guard_d2=1e-8`（项目上界，不是拟合值；推导如下）。只在 `LB2 > nextafter(τ_upper²+guard_d2,+inf)` 时剪枝/停止。若不能确认运算环境、z 超界、区间例程不可用，则该查询关闭所有剪枝（build 时发现任何候选 z 超界或 feature 区间异常，将 index.certified=False；该索引全局禁止剪枝，不得丢弃对应 Block）；允许排序但不能跳过任何候选。
4. guard 推导：|z|≤32，差≤64，单项平方≤4096；普通减法、乘法与不超过 512 次顺序非负累加、除法及 sqrt 再平方的相对误差可用 γ_(L+8)=(L+8)u/(1-(L+8)u)，u=2^-53，绝对误差 < 4096γ_520 ≈2.4e-10；再为两端舍入、次正规数的绝对误差留余量，1e-8 大于 2 倍此界。证明依赖规范运算顺序，无 BLAS reduction、fastmath、FTZ；不满足时禁用剪枝。高精度/区间审计逐层确认；`nextafter` 单次包住最终点估计并不足以修复前面所有运算误差。
5. 正式报告记录 guard 与区间实现成本；不能用未经验证的 prefix sum 代替 canonical norm。若 Day2 无法通过区间审查，则先发布 no-pruning debug 模式，修复前不可验收“安全剪枝”；P1 新路径必须提供同样区间或在边界附近回退。

### 7.4 UPAA (Paper §3.1, Def.7–8, Eq.2–5)

$$r_j=\lfloor jl/m\rfloor,\ r_0=0,\ d_j=r_j-r_{j-1},\quad u_j(X)=\frac{1}{d_j}\sum_{i=r_{j-1}+1}^{r_j}x_i.$$

`edges=(arange(m+1)*l)//m`；使用半开切片，`l=10,m=3 → [0,3,6,10]`，段长 3,3,4，覆盖所有点。`l=5,m=3,x=[1,2,3,4,5]` → `[1,2.5,4.5]`。不是等宽 fractional weighted PAA，不丢尾点。论文 Theorem 1 等长原始 ED 下界：

$$D_{ed}^2(A,B)\ge\sum_j d_j(u_j(A)-u_j(B))^2\ge\lfloor l/m\rfloor\sum_j(u_j(A)-u_j(B))^2.$$

由每段 Cauchy–Schwarz：`(sum diff)^2/d_j ≤ sum diff²`；求和后取段长最小值。针对 Def.6，项目推导的 candidate pair bound：

$$LB_{pair}^2(Q,S)=\frac{\lfloor l/m\rfloor}{l}\sum_j (u_j(\widehat{Q^l})-u_j(\hat S))^2\le D_{usn}^{ed}(Q,S)^2.$$

实现采用两 feature intervals 的 gap（§7.5）替代点差以保证数值安全。可选 tighter weighted pair 使用 d_j/l（Eq.4 的直接推导，非另一个算法），P0 禁止混入以便对照。直接 UPAA(Q) 与 UPAA(S) 计算距离不是合法 pruning bound；即使长度都能整除 m，也需先 scale and normalize。

### 7.5 Set, Block, Envelope, Node bounds (Paper §3.2, §4, §5.1)

定义区间 gap：

$$g([a,b],[c,d])=\max(0,a-d,c-b).$$

Paper Eq.6–9 为未除长度的 ED 集合下界：`sqrt(floor(l_min/m) * sum(g²))`，不能直接用于 D_usn。Eq.14 的实际查询表示：对每个合法长度 l 缓存 `qhat[l] = normalize(scale_uniform(Q,l))`，并取 `L^Q_j=min_l u_j(qhat[l]), U^Q_j=max_l u_j(qhat[l])`。任何长度不能遗漏，即使缩放后相同或常量。

Block `B(a,s,l0)` 的合法集合（Eq.10 的明确边界版本）：

$$\mathcal C_B=\{(a,i,l):s\le i<s+W,\ l_0\le l<l_0+H,\ l_{min}\le l\le l_{max},\ 0\le i,\ i+l\le N_a\}.$$

`start=0,W,2W,...`；`l0=lo,lo+H,...`；空块不存。Eq.11：`L^B_j=min_{S∈B}u_j(hat S)`, `U^B_j=max_{S∈B}u_j(hat S)`。每个候选唯一归属 `(start//W,(length-lo)//H)`，对末块裁剪。Eq.13：排序后每 ws 个块形成不重叠 Envelope，尾组可短；`L^E=min_B L^B`,`U^E=max_B U^B`。节点界必须包住所有 descendant Envelope。所有边界在实现中均外扩（§7.3）。

Paper Eq.15–16 的 envelope bound（L/U 为 SAX 解码后的端点）：

$$t=\lfloor l_{E,min}/m\rfloor,\quad \eta=t/(t+1),\quad LB_{env}^2=\frac{\eta}{m}\sum_j g([L_j^Q,U_j^Q],[\beta_L(SAX(L_j^E)),\beta_U(SAX(U_j^E))])^2.$$

Eq.22 node bound 用 iSAX endpoints，`eta'` 用全局 lo。真实 Block box 或 Envelope float box 的同形式下界是 Eq.18 的直接推论（项目 ablation，不等同 Eq.15 的符号摘要）；Block 使用自己的最小候选长度 l0，Envelope 用实际最小 l0，node 用全局 lo。保守可统一使用 lo 但较松。证明（Thm.3 Eq.17–21）：对任一成员 l≥l_E,min，`floor(l/m)/l ≥ (floor(l/m)/(floor(l/m)+1))/m ≥ eta/m`，区间 gap 不超过任何对应点差；SAX/iSAX outward interval 包住原 box，因此 LB≤D_usn。不要把 η 直接写成 `1/m`、`lo/m` 或忘记 sqrt（比较平方域时两侧都平方）。即使 l 恰可整除 m，论文集合 η 仍可能松。若所有长度均相同，pair bound 更紧，但不是默认 set formula。

### 7.6 Enhanced start-position filter (P1, Paper §5.3 Eq.23–26)

对固定 Block 和 start s'，长度集合 `J=[l0,min(l0+H-1,hi,N_a-s')]`，非空。令 `a=min J,b=max J`，取所有 J 内窗口 μ,σ 的极值（统计必须来自同一个归一化语义），query 的点级 `l_i^Q=min_{l∈J} qhat[l][i]`, `u_i^Q=max...`，i=1..a。取 S 公共前缀原始值 x_i：

$$l_i^S=\begin{cases}(x_i-\mu_{max})/\sigma_{max}&x_i>\mu_{max}\\(x_i-\mu_{max})/\sigma_{min}&\text{otherwise}\end{cases}$$
$$u_i^S=\begin{cases}(x_i-\mu_{min})/\sigma_{min}&x_i>\mu_{min}\\(x_i-\mu_{min})/\sigma_{max}&\text{otherwise}\end{cases}$$

$$LB_s^2=\frac{1}{b}\sum_{i=1}^{a}g([l_i^S,u_i^S],[l_i^Q,u_i^Q])^2.$$

论文分母 l0+H-1；边界裁剪为真实 b 是安全的项目推导（或用名义上界更松）。Eq.24 来自 f=(x-μ)/σ，μ 单调递减、σ 单调符号取决于分子；也可用四个角 min/max 核对。公共前缀平方差≤完整距离平方和；除以最大 b≤除以真实长度。任何 σ=0、统计取消误差、区间不能确认、尺度转换不一致时整组 LB=0 并扫描，不从分母去掉零方差成员。**P1 先用共享坐标系的 interval μ/σ，必要时用枚举 canonical z 的 point box 作独立 oracle；不能把该昂贵 oracle 作为优化算法宣传。** Online normalization（论文 [30]）可用 prefix sum/sumsq 或 rolling/Welford，`variance=E[x²]-E[x]²` 近恒定易消减；区间跨 0 或无法匹配 canonical 定义立即回退。只用它估计过滤时必须覆盖 canonical z 的舍入误差；若无法证明，保留 scan，不启用 Algorithm 2。不能用 ED 的 LB_s 剪 DTW。

### 7.7 Exact top-K contract and proof

CandidateID = `(series_id:int,start:int,length:int)`；Result = `(distance:float64,series_id,start,length)`。以 Python tuple lexicographic ascending 排序，距离真相等再比 ID，不按浮点 tolerance 重新排序；canonical 距离由固定内核定义。max-heap 保存当前最小 K 个唯一结果，根是按完整 tuple 排序的最差项；Python heapq 用 `(-d,-sid,-start,-len,...)` 或有明确 comparator 的 wrapper。堆未满阈值无限，K>C 返回 C 个合法结果，空候选返回 []。允许 overlap/self-match；不做 exclusion zone。`prune iff heap full and safe_lb2 > safe_threshold2`，等距候选可能 ID 更小所以不能用 `>=`。任何候选只处理一次，重复值不同 ID 不去重；仅同 ID 重复是 bug。两阶段按 envelope id 标记已扫描或已安全剪枝，阈值单调不增（使用保守上界可因近并列出现微小变化，但之前剪枝仍对已有 K 个证据成立；不要假设 upper_d2 数值必然单调，证据按 canonical τ 判断）。

**证明链**：分区穷尽且唯一 → 每个 box 包住所有成员 → 下界不大于成员实际距离（§7.3–6）→ 被剪组每个成员严格比已经存在的 K 个候选更远 → 不可能进入确定性 top-K → 其余全部检查 → 无 false dismissals。min-heap 仅当最小未访问节点的安全下界严格超过阈值且 frontier 完整时可停止；若 maxVisit 达到只是 approximate seed，不允许返回为 exact，必须继续 refinement。最终检查 `evaluated + pruned_unique == C`（节点早停需记剩余 frontier 的候选总数，不能再重复统计）。approximate API 若未来开放需 `is_exact=False` 或已有证明、返回 recall 对比，不用“exact”标签。

### 7.8 Bound safety & test matrix

| Bound | Target | Preconditions | Prune? | Tests |
|---|---|---|---|---|
| Eq.2 raw UPAA | equal-length raw ED | m≤l，段同 | 不直接用于 D_usn | 手算、非整除、随机 |
| pair §7.4 | normalized D_usn² | 对应长度 qhat、z S | 是，§7.3 | 所有 l、常量、near tie |
| Eq.8 raw set | min raw ED | 全成员/全 query scale | 否，用 η 转换 | 枚举每成员 |
| Block float box | min D_usn² | 正确归一化、完整分区 | 是 | 尾块、随机 rectangle |
| Eq.15 envelope | min D_usn² | SAX 向外解码，η 正确 | 是 | breakpoints、全组成员 |
| Eq.22 node | min descendant D_usn² | iSAX prefix coverage | 是 | child envelope、同 code、树空 |
| Eq.25 start | min D_usn² | 公共前缀，σ>0，stats interval | 通过 P1 gate 才是 | 四角、σ=0、尾区间 |
| Eq.27–29 DTW | D_usn^dtw | Keogh envelopes, valid c | P0 否 | P2 单独 DP oracle |

### 7.9 Complexity

令 `C=Σ_a Σ_{l=lo}^{hi} max(N_a-l+1,0)`；单长序列 N≥hi 时 `C=R*(N+1)-(lo+hi)*R/2`，上界 NR。B_count≤Σ_a ceil(max(N_a-lo+1,0)/W)*ceil(R/H)，E_count=ceil(B_count/ws)（全局排序；分 batch 时每批分别 ceil），V=O(E_count) 对无 unary 内部链压缩树。论文 §4.3 记 M=hi-lo，候选 O(MN)，Envelope space O(bMN/(kWH))（b 每包络字节，k blocks/envelope），Block 构建 O(M²Nm/W)，Envelope sort O((MN/WH)log(MN/WH))；这些是作者特定高效构建分析，不适用于我们逐候选 builder。其 §5.3 普通扫描 O(ws·W·H·l_avg)，增强 O(ws·W·(l_avg+(1-α)H l_avg))，统计若未能 online 则实际更高。

[D] 本实现 scale cache O(R·l_avg) 时间/空间；oracle/optimized exhaustive O(C·l_avg+C log K) 时间，额外 O(R·l_avg+K+hi) 空间（oracle tiny full sort O(C)）；stream Block 构建 O(C(l_avg+m))，存 B·(2m+metadata) 不存 C 个窗口；SAX O(Bm log 2^b)，固定宽 key sort O(B log B·mb)，Envelope grouping O(Bm)，tree O(E·m²b)（每个 envelope 至多沿 mb 次 bit split，每步扫描 m 选 split，另计稳定分组临时数组），最坏 query O(V log V+E m+C(l_avg+log K))；可用下界减少实际候选，不承诺最坏 sublinear。空间按 §17 实际数组和对象计，不能把候选数、磁盘字节、RSS 混为一谈。

## 8. Algorithm and Data Structure Design

### 8.1 Data flow and storage

```mermaid
flowchart TD
  A[Finite independent series] --> B[Candidate grid]
  B --> C[Canonical z normalization and UPAA]
  C --> D[Block extrema and pointers]
  D --> E[invSAX sort]
  E --> F[Envelope SAX and block refs]
  F --> G[Static USI-style tree]
  Q[Query] --> H[Scale and normalize per length]
  H --> I[Query box]
  G --> J[Best-first seed]
  I --> J
  F --> K[Exact envelope refinement]
  J --> K
  K --> L[Exact candidate scan / optional LB_s]
  L --> M[Deterministic top-K]
  B --> O[Independent exhaustive oracle]
  H --> L
  M --> P[Compare IDs and distances]
  O --> P
```

原始数组只有一份（view / memmap optional），Block pointers 可无损重建候选坐标；目标索引不永久保存 per-candidate UPAA、不复制全部片段。Envelope 表保存排序后的 Block refs，不永久保留 Block float bounds（Block ablation 单独保留并计空间），query cache 每长度保存一份归一化 Q。查询仅访问对应 raw slice；内存版无需虚构 disk layout。

### 8.2 SAX, iSAX and invSAX (Paper §2.2, §4.2.1)

[D] SAX 固定最大 cardinality 256 (b=8)；分位点 `breaks=norm.ppf(arange(1,256)/256)`，外端点 ±inf；实际值 `searchsorted(breaks,x,side='right')` 落在 `[β_j,β_{j+1})`，bound 用闭区间扩大安全。冻结生成断点 float64 bytes 与 SHA；不假设所有归一化 UPAA 服从正态，分布只影响分组质量，不影响包含性。对 lower 和 upper **分别**编码已外扩的真实端点；不得只编码中心点。iSAX `prefix = full_symbol >> (b-depth)`，depth∈[0,b]，解码 `[breaks_full[prefix << (b-depth)], breaks_full[(prefix+1) << (b-depth)]]`，`breaks_full` 含 ±inf。边界相等、正负无穷端点在 gap 计算中只选有意义的有限分支；非有限特征本身不接受。

Eq.12 的 `LU^B=(L1,U1,...,Lm,Um)`，对 2m 个 full SAX code 从 MSB 到 LSB，按向量位置交织。以 lexicographic big-endian byte string 表示，`2*m*b` bits；不要在 m=8,b=8 时塞入 uint64。稳定排序 `(inv_key, series_id, start, len0)`。论文 §4.2.1 的 `SAX(011,101,001)` → `010100111`；B1 示例 lower `(00,10,00)` upper `(01,10,01)` → `001100010001`。测试这两个以及 m=16、breakpoint tie、全同 key。invSAX 仅影响 grouping/order，不作为 pruning bound。

### 8.3 Index builder and static tree

```text
for series in sorted IDs:
    for s in range(0, max(0,N-lo+1), W):
        for l0 in range(lo, hi+1, H):
            initialize box to empty; count=0
            for i in clipped_start_range(s):
                for l in valid_lengths(i,l0):
                    z=normalize(T[i:i+l]); accumulate outward UPAA bounds
                    count += 1
            if count>0: append BlockRef + bounds + count
encode each Block's lower and upper; interleave; stable sort
for each contiguous slice of ws blocks:
    envelope bounds = componentwise union; count=sum block counts
    encode endpoints; append offset/size/count/min_length
release temporary block extrema and keys for compact mode
build optional USI tree; construct sequential order by min(series_id,start,len0)
```

[D] Tree target is a static bulk construction preserving §4.3 semantics, not original dynamic insertion. Root has sparse children keyed by first bit of each lower SAX symbol (max 2^m, never allocate dense 2^m table). Each child's region prefix vector `(prefix_j,depth_j)` encloses its routed lower endpoint codes. If bucket > leaf capacity `64`, choose lowest dimension index with max number of distinct next-bit-divisible lower codes (prefer balanced non-empty split; ties lowest index); if no immediate separating bit, consume common bits until first difference in any dimension; when all codes identical or depth exhausted, overflow leaf allowed and recorded. Internal binary split increases exactly one coordinate prefix depth, compressed common-bit chains allowed. For each node, store routing lower prefix (or actual min code at chosen depth) and `upper_prefix_j=max(full_upper_symbols_j)>>(b-depth_j)` at matching depth; `β_L(lower_prefix)≤every lower endpoint`, `β_U(upper_prefix)≥every upper endpoint`. Root lower depth=0, upper depth=0, bound zero. Verify leaf contains every envelope exactly once; parent decoded interval covers descendant real boxes (parent numerical interval need not equal union). Node candidate count sum of descendant counts. Array offsets avoid copying refs into each node; recursion depth ≤mb +1, iterative implementation if necessary. Keep `sequential_env_ids` and `visited` separately. If implementation has only real-valued boxes / generic BVH, label it different from USI and do not call Eq.22 implemented.

### 8.4 Search design (Algorithm 1 adaptation)

```text
prepare_query(q, config) -> QueryCache
R = TopK(K); processed = bool[E] false; stats = counters
if method == USI:
    push(root,0) in frontier min-heap
    while frontier not empty and visited_leaves < max_visit:
        pop smallest safe LB2
        if safe prune: count all descendant candidates as pruned; mark subtree envelopes
                       (or if min frontier certifies all: account remaining frontier; return)
        elif internal: push children with safe LB2
        else: visit leaf; for env in leaf: check_env_once(env)
for env in sequential_env_ids (flat uses this only):
    if not processed[env]: check_env_once(env)
return sorted(R), stats, exact=True

check_env_once(env):
    assert not processed[env]; processed[env]=True
    if safe envelope prune: stats.pruned_env += env.count; return
    for block_ref in env:
        optional start_filter: if certified LB_s prunes, count all members at start
        for candidate in remaining valid grid positions:
            d = exact canonical distance (qhat[length], raw slice)
            update unique heap using (d,id); if inserted compute upper bound
```

[D] 不要求复制论文的磁盘顺序扫描：本内存版按 envelope 最小 raw pointer 顺序，跨 Envelope 的实际 raw blocks 仍可能不连续，因此只称 deterministic refinement；若要复现 paper sequential scan 需另建按 raw pointers 的全局次序、访问 I/O 证据。树剪枝后标记整子树 envelope（O(E) 最坏）；也可将其留给 refinement 重新安全判断，但不能重复计数。max_visit=0 则完全 flat refinement；默认 5（paper §6.1.2）；-1 / None 表示不限（API 用 None）。正式方法对 flat/USI 使用相同 Envelope bytes 和 refinement order，唯一变化 seed/tree。P1 Algorithm 2 仅替代 check_env 内部 scan，不改变全局剪枝条件。

### 8.5 Implementation invariants and optimization boundary

性能热点必须以 profiling 定位。Python 仅按 block/envelope 发起 coarse-grained kernel；Numba kernel 内遍历候选，不把每个 CandidateID 变成 Python object。可以先做 `scan_block` 返回局部 top K（因为全局 top K 是所有不相交块局部 top K 的子集），随后 Python merge；计数仍按完整候选。局部堆 tie 一致、不得因局部筛选忽略 global threshold 逻辑。P0 baseline 同样可按连续 grid tiles 批处理，不能人为慢化。UPAA/区间构建 O(l) 但 workspace 可复用。对 `prefix` 优化先测 oracle 与边界；不同规范归一化 kernel 禁止同一图中直接比较，除非完整披露并额外同内核消融。

## 9. Technology Stack and Environment

| Option | 优势 | 风险 | 决策 |
|---|---|---|---|
| A Python + NumPy only | 阅读简单、快速测试、无编译工具链 | 大量窗口 Python loop 慢，临时 array/objects 多 | oracle + emergency 小规模模式 |
| B C++ first | 与论文语言相近，紧凑内存和高性能 | 5天内构建/ABI/Windows toolchain/内存安全/测试成本高，组员能力未知 | 不选；未来单独同语言重现 |
| C Python + Numba | Python 协作和分析，JIT loop，少量数组，共享内核公平 | JIT cold start、version compatibility、nextafter/heap 实现需 smoke；不是论文原语言 | **唯一主路线**，单线程 CPU |

计划 Python 3.11 x64，NumPy 1.26.4、Numba 0.60.0、SciPy 1.13.1、pytest 8.3.3、Hypothesis 6.112.0、matplotlib 3.9.2、psutil 6.0.0；这些是候选固定版本，未在目标 Windows 机器实际安装。Day1 若安装失败，由集成人核对 PyPI/wheel 兼容矩阵并一次性更新 lock + ADR，所有人使用相同 versions。pandas 不必需，数据可用 csv/std lib；无数据库服务器、Web UI、GPU、conda 强制依赖。`pyproject.toml` 声明 dependencies / setuptools package src layout，`requirements-lock.txt` 记录实际验证后的完整 freeze（含传递依赖）。开发工具 ruff optional；用 `pytest` + `python -m compileall src` 基本检查。

计划命令（PowerShell，环境建立命令可直接执行；项目自身 CLI 要实现后才可运行）：

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install numpy==1.26.4 numba==0.60.0 scipy==1.13.1 pytest==8.3.3 hypothesis==6.112.0 matplotlib==3.9.2 psutil==6.0.0
# after pyproject exists:
.\.venv\Scripts\python.exe -m pip install -e . --no-deps
.\.venv\Scripts\python.exe -m pip check
$env:OMP_NUM_THREADS='1'; $env:MKL_NUM_THREADS='1'; $env:OPENBLAS_NUM_THREADS='1'; $env:NUMBA_NUM_THREADS='1'
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip freeze
```

WSL2 optional: `wsl -l -v` 先确认已安装；Ubuntu shell `python3.11 -m venv .venv; source .venv/bin/activate`（前提已安装 Python 3.11/venv），同 lock，`export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 NUMBA_NUM_THREADS=1`。不在 Windows 和 WSL 之间混合同一性能表。所有正式计时用同一设备、同一 OS、插电固定电源模式，记录实际版本、CPU 型号与线程配置；JIT 测试 `nextafter`, `ldexp`, stable norm, deterministic heap、cold compile；Numba 不可用则全方法切 NumPy/Python，缩到 1k–5k，不能混比。

## 10. Repository Architecture

以下均为计划文件，根目录只有本规范是当前已生成文件。

```text
CIVET_PROJECT_SPEC.md
AGENTS.md                   # Cursor-facing short rules, points here
README.md
pyproject.toml
requirements-lock.txt
.gitignore
src/civet/
    __init__.py
    types.py                # frozen interfaces / config / counts
    data.py                 # read store, validate, candidate grid
    distance.py             # canonical normalization, scale, ED, cache
    oracle.py               # independent slow implementation
    baseline.py             # optimized exhaustive search
    upaa.py                 # UniSeg and outward features
    bounds.py               # safe bounds, pruning policy
    blocks.py               # block construction/table
    sax.py                  # breakpoints, symbols, invSAX
    envelopes.py            # envelope construction/table
    usi.py                  # static prefix hierarchy
    search.py               # exact search / topk / instrumentation
    filtering.py            # P1 Algorithm 2, default disabled
    cli.py                  # subcommands
    bench.py                # worker, runner, limits, records
    plots.py                # CSV to figures
    extension.py            # RQ4 experiment only
scripts/
    fetch_gap.py
    generate_synthetic.py
    prepare_data.py
    generate_queries.py
configs/
    smoke.json
    core.json
    ablation.json
    distribution.json
    scalability.json
tests/
    test_distance.py
    test_oracle.py
    test_upaa.py
    test_bounds.py
    test_blocks.py
    test_sax.py
    test_envelopes.py
    test_usi.py
    test_search.py
    test_filtering.py
    test_data.py
    test_bench.py
    test_extension.py
data/
    raw/                    # ignored
    processed/              # ignored except tiny fixtures
    queries/                # tiny synthetic fixtures tracked, large ignored
    manifests/              # metadata / checksums tracked
 results/
    pilot/                  # never mix with formal
    formal/<experiment_id>/ # configs/raw/env/summary/status
 figures/<experiment_id>/
 docs/
    math.md
    decisions.md
    progress.md
    sources.md
    report.md
    video_script.md
    contributions.md
 references/README.md       # DOI + links, PDF locally ignored
```

No external service dependencies. `tests/fixtures` tiny fixed arrays and expected outputs may be tracked, never formal performance numbers. `.gitignore` covers `.venv`, `__pycache__`, numba caches, `.pytest_cache`, large/raw datasets, local PDF/temporary indexes; formal CSV/figures small enough tracked or release attachment with checksums. Each module single owner; §19. API changes require PR + reviewer.

## 11. Module Interfaces and API Contracts

All signatures below are planning contracts, not implemented code. Type alias `F64 = NDArray[np.float64]`, `I64 = NDArray[np.int64]`, `U8 = NDArray[np.uint8]`, shapes explicitly below. Config is frozen dataclass; `SeriesStore` immutable tuple of sorted records, `SeriesRecord(id:int,values:F64, metadata:dict)`; arrays contiguous and read-only at Python boundary. CandidateID and Match are frozen dataclasses, Match key defined in §7.7; kernel may use equivalent primitive tuples. `LengthRange(lo:int,hi:int)`; `IndexConfig(lengths:LengthRange,m:int=8,W:int=8,H:int=8,ws:int=4,sax_bits:int=8,leaf_capacity:int=64)`; `SearchConfig(k:int=1,max_visit:int|None=5,method:str='usi',certified_pruning:bool=True,enhanced_filter:bool=False)`; mismatch build/query config raises `ValueError`. `SearchResult(matches:tuple[Match,...],stats:SearchStats,is_exact:bool)`; timeout yields external status only, no exact partial result. `BoundBox(lower:F64,upper:F64)`; `QueryCache(z_by_length:tuple[F64,...], lower_by_length:F64[R,m], upper_by_length:F64[R,m], box:BoundBox, lengths:LengthRange)`; index holds config and dataset manifest hash, verify before reuse. Index mode enum `pair`, `block`, `envelope`, `usi`; baseline has separate API. No implicit globals for thresholds/config.

### 11.1 Core algorithm / data contracts

| Module/path; paper | Signature and data structure | Pre/post / pseudocode | Complexity | Tests, acceptance, typical errors |
|---|---|---|---|---|
| types.py; Problem 1, project API | `validate_config(cfg)->None`; `CandidateID`, `Match`, `SearchStats`, configs | frozen; invalid values rejected; Match.key tuple | O(1) | test defaults, K>0, length/m bounds; don't mutate configs |
| data.py; §2.1 | `load_store(manifest:Path)->SeriesStore`; `candidate_count(store, lengths)->int`; `iter_candidates(store,lengths)->Iterator[CandidateID]`; `get_slice(store,id)->F64` | sorted IDs, finite vectors, no crossing; nested start/length with valid end; count formula | O(N) validate, O(C) enumerate, view O(1) | data fixtures, end boundary, nonfinite rejection; no copies or off-by-one |
| distance.py; Def.4–6 | `scale_uniform(q:F64,p:int)->F64`; `normalize(x:F64)->F64`; `distance_from_z(qz:F64,sz:F64)->float`; `distance_ed(q:F64,s:F64)->float`; `upper_d2(qz,sz)->float`; `prepare_scaled(q,lengths)->tuple[F64,...]` | §7.2–3; normalized equal lengths; upper computed only for accepted matches; finite result or error | O(l), cache O(sum l) | hand cases, extreme, constant, order, max z; no float ceil, no premature normalization |
| oracle.py; Def.4–6/Problem 1 | `oracle_distance(q,s)->float`; `oracle_search(store,q,lengths,k)->tuple[Match,...]` | independent loops, rational ceil via divmod or Fraction, math.fsum / Decimal test; full sort tiny sets, no shared canonical normalize/UPAA/heap | O(C·l+C log C), O(C) | fixture exact IDs; crosscheck canonical near ties; no reuse of index search enumeration for oracle |
| baseline.py; Problem 1 | `exhaustive_search(store,q,lengths,k)->SearchResult`; `scan_tile(values,qcache,coords,k)->local matches+stats` | all valid candidates; no pruning; canonical distance, local heaps merged; stats.evaluated=C | O(C·l+C log K), small workspace | oracle comparison; optimized baseline profiling; no Python intentionally slow loop in benchmark |
| upaa.py; Def.7–8 | `segment_edges(l,m)->I64[m+1]`; `upaa(z,m)->F64[m]`; `upaa_interval(z,m)->BoundBox`; `prepare_query(q,cfg)->QueryCache` | floor partition; per-length cache; union bounds via min/max; interval encloses true segment mean of canonical z | O(l+m), cache O(R(l+m)) | nondivisible lengths, m=1/l, intervals vs Fraction; no fractional PAA or discarded tail |
| bounds.py; Eq.2,15,22 | `gap_interval(a,b,c,d)->float`; `pair_lb2(qbox,sbox,l,m)->float`; `box_lb2(query,box,min_length,m)->float`; `can_prune(lb2,heap)->bool` | all returned LB2 downward; cfg/shape valid; §7.3; inf threshold until full; unknown=0 | O(m), prune O(1) (cache heap upper threshold) | each member inequality and false dismissal adversarial; no compare LB² to D |

### 11.2 Indexing / Search contracts

| Module/path; paper | Signature and data structure | Pre/post / pseudocode | Complexity | Tests, acceptance, typical errors |
|---|---|---|---|---|
| blocks.py; Def.9 | `build_blocks(store,cfg)->BlockTable`; `iter_block_ids(ref,store,cfg)->Iterator[CandidateID]`; refs I64[B,3], counts I64[B], lower/upper F64[B,m] | enumerate grid and clip; append only nonempty; per-candidate canonical z + outward feature; immutable arrays | §7.9 | union equals C, no overlap, all member features contained; never create C×l matrix |
| sax.py; Eq.12 | `make_breakpoints(bits)->F64[2^b+1]`; `encode(values,breaks)->U8`; `decode_prefix(symbol,depth,breaks)->tuple[float,float]`; `invsax_key(lower_codes,upper_codes,bits)->bytes` | only finite code inputs; b≤8; closed decoding; MSB-first interleave | O(m log 2^b + mb) | two paper bit examples, ±inf endpoint, 128-bit key; never midpoint-only bound |
| envelopes.py; Def.10 | `build_envelopes(blocks,cfg)->EnvelopeTable`; `envelope_box(table,eid)->BoundBox` | sorted refs I64[B,3], env_offsets I64[E+1], env_counts I64[E], min_lengths I64[E], lower/upper_codes U8[E,m], sequential_env_ids I64[E]; store block_counts I64[B]; no float block boxes in compact index | O(B log B·mb) | last group, stable sorting, count/coverage; avoid overlapping sliding windows |
| usi.py; §4.3 Eq.22 | `build_usi(envs,cfg)->USI`; `node_box(usi,node_id)->BoundBox`; `iter_descendant_envs(usi,node_id)->Iterator[int]` | static nodes contain prefix/depth U8[m], upper U8[m], child IDs or leaf envelope ranges, candidate count; root sparse; §8.3 | §7.9 | equal key overflow, parent coverage, every leaf unique; no routing solely by center or invalid upper |
| search.py; Algorithm 1 | `TopK(k).offer(match,upper_d2)->bool`; `.threshold2()->float`; `.sorted()->tuple`; `exact_search(store,index,q,search_cfg)->SearchResult`; `check_env_once(...)` | max heap on complete tuple; frontier min-heap; processed bitmap; §8.4; scan_tile local top-K permitted, upper recomputed accepted items | §7.9 | all variants exact vs baseline, max_visit=0/1/5/None, K>C, tie ordering, counts; no duplicate seed/refinement |
| filtering.py; Algorithm 2 | `start_lb2(store,ref,start,qcache,cfg)->float`; `scan_envelope_enhanced(...)->None` | pointwise intervals and certified stats; return zero for uncertainty; default disabled | paper O(l) with online stats; actual measured incl stats | four corners vs enumerated point oracle; zero variance fallback; no use unverified rolling variance |

### 11.3 Data processing / experimentation contracts

| Module/path | Signature / output | Pre/post / algorithm | Complexity / tests / acceptance |
|---|---|---|---|
| scripts/fetch_gap.py, prepare_data.py | `fetch_gap(dest:Path)->Path`; `prepare_gap(raw,dest,max_points)->manifest` | download atomic `.part`, verify SHA locally, parse semicolon rows, split on invalid/missing/timestamp gap, select chronological prefix segments, manifest | O(rows); fixture missing/date parsing, no network in unit tests; actual source attribution |
| scripts/generate_synthetic.py, generate_queries.py | `generate(kind,n,seed)->F64`; `make_queries(store,lengths,num,seed,mode)->manifest` | local RNG PCG64, query IDs/positions/noise seed, lengths explicit; no implicit filter | O(N + q*l); deterministic bytes, no self leakage claim; fixed shared workload |
| bench.py | `run_worker(config,method)->records`; `run_experiment(config_path,out)->int`; `index_bytes(index)->dict`; `measure_peak(pid)->...` | isolated worker, warmup, timed query only plus inclusive costs; fail-safe supervisor; append rows and status | O(records) memory or streaming; fake timing only test fixture, timeout simulation, schema validation |
| extension.py | `generate_ar1(n,rho,innovations)->F64`; `sample_bound_quality(index,qcache,ids)->records` | §14 fixed seed; separate measurement not benchmark timer | O(n + sampled*l); check paired innovations and exact ID parity, no hypothesized results hardcoded |
| plots.py | `make_figures(result_dir:Path,out:Path)->list[Path]` | read formal CSV only, validate success rows/paired keys; no fabricated missing values; emit PNG+PDF | O(rows); tiny mock data labelled fixture, no fixture in results/formal; chart counts and labels correct |
| cli.py | `main(argv:list[str]|None=None)->int` | argparse subcommands, validate inputs, explicit errors, no implicit network or deletion | test `--help`, smoke pipeline, nonzero failure exit |

`SearchStats` fields: `total_candidates`, `exact_evaluated`, `pruned_pair`, `pruned_block`, `pruned_env`, `pruned_node`, `pruned_start`, `visited_nodes`, `visited_leaves`, `visited_envelopes`, `bound_calls`, `uncertified_fallbacks`, `heap_updates`, `seed_exact_evaluated`, `refinement_exact_evaluated`. Each candidate assigned exactly one terminal disposition; pair/Block/Envelope/node/start counters are disjoint. `pruned_candidates=sum(...)`; `pruning_ratio=pruned_candidates/total_candidates` if >0 else null. ST1 = env + node (paper), ST2 = start; pair/block ablations separately. No counting bound calls as candidate count. `index_bytes` returns logical nbytes by component (unique buffer owners only), Python overhead estimated separately, RSS measured in supervisor. Index build stats include C/B/E/V and transient memory.

## 12. Detailed Implementation Tasks

统一任务格式：每行是一个 task card，字段 `Task ID / Title / Priority / Owner / Dependencies / Estimated Effort / Objective & Paper Reference / Input → Output / Requirements & Files / Tests & Acceptance / DoD / Fallback / Status`。估时为有效人时，非承诺。表中 DoD 除局部条件外均要求 PR、reviewer、命令及测试结果记录 `docs/progress.md`，失败/风险保留；不预勾。角色见 §19。任务按依赖推进，P0 未验收不扩大 P1/P2。

| Task ID / Title | Priority / Owner / Effort | Dependencies | Objective / paper; Input → Output | Requirements / files | Tests & Acceptance / DoD | Fallback / Status |
|---|---|---|---|---|---|---|
| ENV-001 Bootstrap | P0 D 2h | — | reproducible environment; machine → lock | pyproject, requirements-lock, gitignore, AGENTS; install & check Numba nextafter/ldexp | clean venv import, pytest smoke, lock and actual version recorded | all-method Python fallback; [ ] |
| PAPER-001 Source audit | P0 A 2h | — | §2–6 + [R2–3]; PDF/URLs → decisions/sources | repo provenance, license, paper mapping, author build attempt if safe; docs/math.md, sources.md | second member signs definitions 4–8 and Eq.15/22; log inaccessible files | paper-only, no copying; [ ] |
| API-001 Freeze contracts | P0 A 1h | PAPER-001 | Problem1; config → types | types.py, tests/test_types.py; §11 | invalid cfg, frozen IDs, API reviewed by B/C/D | simplify features not change types silently; [ ] |
| DATA-001 Store and enumeration | P0 B 2h | API-001 | §2.1; manifest → SeriesStore | data.py, test_data.py; finite, independent records | tiny counts exact, no crossing, empty result | small inline fixtures; [ ] |
| MATH-001 Canonical distance | P0 A 4h | API-001, ENV-001 | Def.4–6; Q,S → D | distance.py, test_distance.py; §7.2–3 | ceil fixtures, 0/2, constant/extreme tests, fastmath off | NumPy consistent kernel; [ ] |
| BASELINE-001 Independent oracle | P0 A 2h | API-001 | Def.6 / Problem1; tiny T,Q → sorted matches | oracle.py, test_oracle.py; independent enumeration + fsum | 20 hand/random fixtures, no shared algorithm code | tiny Decimal or loop only; [ ] |
| BASELINE-002 Optimized exhaustive | P0 A 3h | MATH-001, DATA-001, BASELINE-001 | Problem1; store,Q,K → SearchResult | baseline.py; tile scan/heap, same kernel as indexed | IDs exact canonical, oracle distance close; evaluated=C | smaller batches, no JIT mode across all; [ ] |
| DATA-002 Synthetic generator | P0 D 2h | API-001 | §6.1 SYN + fixtures; seed → manifest | generate_synthetic.py, test_data.py | deterministic, planted scale known, independent runs | fixed small fixtures; [ ] |
| DATA-003 Real dataset preparation | P0 D 3h | DATA-001 | §6.1; UCI zip → segments | fetch_gap.py, prepare_data.py, sources.md | manifest, license, checksum, gap split, real small dataset readable | UCI Appliances alternate per §15; [ ] |
| DATA-004 Workload generation | P0 D 2h | DATA-002, DATA-003 | §6.1 queries; seed/data → query manifest | generate_queries.py; disjoint seed sets, noise recorded | all methods same IDs, valid scaling, self flag | fixed generated queries saved; [ ] |
| UPAA-001 Uniform features | P0 B 3h | MATH-001, API-001 | Def.7–8 Thm1; z → feature boxes | upaa.py/test_upaa.py; floor, outward arithmetic | hand nondivisible; Fraction containment, randomized | small certified Python path; [ ] |
| UPAA-002 Bounds & numeric audit | P0 A 4h | UPAA-001 | Eq.8,14–22; boxes → LB² | bounds.py, tests/test_bounds.py; guard derivation, query cache | sample all members, exact oracle bound, ties and rounding; no unsafe mode | disable uncertain prune, repair before MVR; [ ] |
| INDEX-001 Block build | P0 B 4h | DATA-001, UPAA-001 | Def.9 Eq.10–11; store → BlockTable | blocks.py; streaming loops | exact partition with clipped last block, count=C, no C copies | slower builder, reduce N; [ ] |
| INDEX-002 SAX and invSAX | P0 B 2h | UPAA-001 | Eq.12, §4.2.1; boxes→codes/keys | sax.py/test_sax.py | 2 paper examples, cardinality edges, stability | Python bytes sort, no uint overflow; [ ] |
| INDEX-003 Envelope construction | P0 B 3h | INDEX-001/002, UPAA-002 | Def.10 Eq.13/15; blocks → env table | envelopes.py; sorted chunks, drop extrema | all descendants contained; bytes/count/offsets correct | flat SAX Envelope mandatory; [ ] |
| SEARCH-001 TopK & flat exact | P0 C 5h | API-001, MATH-001, INDEX-003 | Algorithm1 refinement; env,Q → exact | search.py; heap, visited, stats, pair/block modes | K ties, no self exclusion, canonical baseline, C accounting | flat exact first; [ ] |
| INDEX-004 Static USI | P0 target B 5h | INDEX-003 | §4.3 Eq.22; env → USI | usi.py; sparse root, prefix splits, upper bound | child coverage, equal-code overflow, all leaf ids once | Day3 MVR no tree; [ ] |
| SEARCH-002 Best-first refinement | P0 target C 4h | SEARCH-001, INDEX-004 | Algorithm1; USI,Q → exact | search.py; seed max_visit, refinement, no duplicate | max_visit 0/1/5/None identical; node prune count | use flat only; [ ] |
| TEST-001 End-to-end correctness | P0 C 5h | BASELINE-002, SEARCH-001/002 | Thm1–3; all modes → audit log | tests/test_search.py, test_bounds.py; property and adversarial suite | ≥200 small random workloads, all top-K IDs/order equal canonical, ≥1000 bound checks each layer | failing mode disabled; stop formal experiments; [ ] |
| EXP-001 Bench harness | P0 D 5h | API-001, BASELINE-002, DATA-004 | §6; configs→raw logs | bench.py, cli.py, configs/smoke.json; process limits and environment | fake timeout test, smoke same query hashes, counters, raw schema | sequential worker, smaller config; [ ] |
| EXP-002 Pilot / core benchmarks | P0 D 4h | EXP-001, TEST-001 | Fig7,9,10,12; real/SYN → results | configs/core.json/scalability.json; §16 gates | full core at smallest N, correctness statuses, no unlogged failures | shrink all methods equally, report skipped tiers; [ ] |
| EXP-003 Ablation and bytes | P0 C 3h | TEST-001, EXP-001 | §4/5, Table2; modes → comparisons | configs/ablation.json, index_bytes, bench | same workload, pair/block/env/tree variants as available, separate build/rss | mandatory baseline/block/env, disclose missing tree; [ ] |
| EXT-001 Distribution study | P0 minimal / P1 full D 4–6h | EXP-001, SEARCH-001, DATA-002 | RQ4 §14; paired innovations → metrics | extension.py, distribution.json; 2–3 regimes, bound sample | exact parity, widths/tightness/pruning, no fake novelty | two regimes 3 seeds, 10 queries; [ ] |
| EXP-004 Plot & interpret | P0 D 3h | EXP-002/003, EXT-001 | §6 plots → figures | plots.py; 8 planned figure types, automatic | raw hash, units, failed rows indicated, no interpolated results | combine panels / fewer optional axes; [ ] |
| FILTER-001 Enhanced scan | P1 A 5h | TEST-001, UPAA-002 | Eq.23–26 Alg2; start group→LB | filtering.py; certified stats + optional rolling, default off | inequality, σ=0 fallback, exact parity, timing includes precomputation | disable and report; [ ] |
| OPT-001 DTW/approx future | P2 C 4h+ | target delivered | §5.4 / §6.3; optional | future modules separate; no ED LB reuse | DP or recall test | not scheduled by default; [ ] |
| DOC-001 README and release | P0 B 2h | ENV-001, SEARCH-001, EXP-001 | course source; clean clone → runbook | README, AGENTS, sources, release tag | fresh checkout peer smoke, links, commands actual | remove unsupported feature claims; [ ] |
| DOC-002 English report | P0 A lead, all 8h total | PAPER-001, TEST-001, EXP-004 | course 50%; evidence → report.md/PDF | §21, actual results only, group info/contributions | 9 headings, formulas, figure provenance, limitations | report MVR honestly; [ ] |
| DOC-003 English video | P0 C lead, all 4h total | TEST-001, EXP-004 | course 20%; evidence → video | docs/video_script.md; record 5–8min | accessible URL checked, English narration, actual demo | recorded terminal/results if live unstable; [ ] |
| DOC-004 Final audit & submission | P0 D 3h | DOC-001/002/003 | course; artifacts → submitted packet | acceptance checklist §23, links and PDF final | clean checkout, release commit, video length, report filename, course portal proof | no optional changes after freeze; [ ] |

Estimated core task effort roughly 90–100 person-hours plus group review, writing, meetings, reruns and integration; 4×5×6–8=120–160 planned person-hours (not confirmed). A/B/C/D balance and daily allocations §18; not all tasks run serially. If B or A is overloaded, split reviews and integration with C after flat path; do not move critical mathematical ownership silently.

## 13. Baseline and Correctness Verification

### 13.1 Method labels (no paper baseline impersonation)

| ID | Method | Definition | Role |
|---|---|---|---|
| oracle | Independent exhaustive reference | independent math, all tiny candidates, full sort | correctness only, not speed baseline |
| exhaustive | Optimized Exhaustive Variable-Length Search | canonical kernel, all candidates, no index, no prune | main fair baseline |
| pair | UPAA candidate filtering | compute per candidate feature on-the-fly, pair LB, then exact; not persist C features | representation ablation; includes feature overhead |
| block | Block float-box filtering | same grid, retain B float bounds, flat traversal, scan surviving blocks | compression ablation |
| envelope | CIVET-inspired flat SAX envelope search | invSAX sorted group, Eq.15, no hierarchy | MVR / grouping ablation |
| usi | CIVET core ED, static USI-style | same compact env, Eq.22, Algorithm1 seed + refinement | target |
| usi_enhanced (or envelope_enhanced if MVR) | plus Algorithm2 | only certified §7.6 start filter | optional original component reproduction |

For pair, compute features from canonical z already generated, so it may not save normalization or ED cost; no exaggerated speedup expected. Space comparison can additionally estimate hypothetical per-candidate UPAA table `16mC` bytes, explicitly analytical, not actually allocate; measured block index vs compact envelope measured. Block vs Envelope changes both grouping and quantization; isolate envelope grouping vs quantization optional float-envelope diagnostic (no new algorithm name), and sorted vs unsorted grouping control optional. `usi` vs `envelope` shares same array bytes and sequence order, measures tree seed cost/benefit not just a different distance implementation. `enhanced` vs parent method identical configuration. Original UCR, UCR-US, ULISSE (§6.1.2) not implemented; cannot claim outperforming them. Original paper compares all C++ and larger datasets; our measured speedup only vs our local exhaustive baseline, not paper speedups.

### 13.2 Tests and validation gates

| Suite | Deterministic examples / property | Required acceptance |
|---|---|---|
| test_distance | `[0,10,20]` scale p2/p5; constant zero; identical/negative affine; lengths 2,3,17,64,512; ±1e300, ±1e-300, near equal `nextafter` | correct hand outputs, finite or documented explicit error, no silent omit; independent oracle |
| test_upaa | l=5,m=3; l=10,m=3; m=l/m=1; `lo=m`; segment coverage | exact floor edges and all points; Fraction or Decimal interval containment |
| test_bounds | random pairs with all length residues; boxes for every block/Envelope/node; breakpoints ±ulp; threshold equality; normalized constant mixtures | >=1000 sampled inequalities per implemented layer, for tiny sets enumerate all; use Fraction/high precision on canonical z for certified LB²; fail on strict overshoot |
| test_blocks/envelopes/usi | N<lo, N=lo, N=hi-1, clipped last W/H/ws; duplicate series; all identical SAX keys; repeated lower codes | exact disjoint union, per-member feature containment, all pointers in range; deterministic order |
| test_search | K=1,3,10, C+1; identical candidates in reversed traversal order; multiple series, no crossing; query shorter/longer than range; max_visit 0/1/5/None | at least 200 tiny randomized workloads (fixed seed + Hypothesis), each active mode exact IDs/order vs exhaustive; no false dismissals; C accounting |
| test_filtering P1 | σmin=0, positive/negative numerator, near-zero variance, clipped H, J one length | start bound against every length, exact parity; uncertain fallback count |
| test_bench | timeout child, schema keys, missing status, warmup separation, empty candidates, different query hash | no partial exact claims, no mispaired speedups, actual raw files |

Tests should use independent candidate enumeration in oracle. Seed `20261125` for regression; Hypothesis profile deterministic CI with `derandomize=True`, `max_examples=100` and store failure repro examples in `tests/fixtures`. Verify each seed failure before retrying; no pytest xfail for known mandatory correctness defects. Formal benchmark correctness: for every query/active method at core small N, baseline match IDs and canonical distances; for larger scale only if exhaustive completed, otherwise report `not_verified` and don't use unverified comparison in main speedup. Approximate P2 recall separately. Compare near ties using canonical oracle plus high precision diagnostic, never round distance before tie sort. Manual paper sanity review by two members; test counts are requirements, not claimed executed.

## 14. Independent Research Extension

### 14.1 Candidate comparison (Paper §6.1.3, §6.2–6.4)

| Candidate | Paper overlap and nature | Cost estimate | Correctness impact / feasibility | Decision |
|---|---|---|---|---|
| A Adaptive W/H/ws | Fig5 already sweeps W,ws,H,m; Fig6 initial m tuning, §6.1.3 user chooses W/ws by space | 1–2 days for actual adaptive method | new tuning protocol, rebuilds, easy confounding | reject as primary; basic sensitivity is replication |
| B Memory-budget-aware config | paper already matches ULISSE index sizes, Table2 time/space | 0.5–1 day simple grid, but not new algorithm | safe if same candidate universe | useful engineering, overlap high |
| C Query-adaptive traversal | Alg1 maxVisit and Fig11 approximate accuracy already; exact adaptive scheduling could differ | 1–2 days | new termination audit and fairness | reject due time |
| D Data-distribution-aware pruning | paper compares real/SYN and parameter sweeps, SYN Gaussian random walk, noisy queries; no controlled AR(1) dependence experiment described | 4–6 person-hours | no math changes; local small datasets | **selected** |
| E Financial retrieval case | Fig1 stock shapes already motivates CIVET; independent use case not algorithm innovation | 0.5–1 day + data rights/API risk | safe boundaries needed | appendix only |

No claim of literature-wide novelty. D is an independent empirical research hypothesis not already identical to a paper experiment based on §§6.1–6.4. It is feasible even if MVR only and yields interpretable negative results.

### 14.2 Selected study protocol (all 18 design items)

1. **Motivation**: Adjacent subseries overlap and similar feature groups share index summaries. Their compactness in bytes is controlled largely by W/H/ws, but tightness depends on signal structure. Need explain why pruning varies even at equal size.
2. **RQ**: At fixed N, lengths and index config, how does temporal autocorrelation alter UPAA box widths, lower-bound tightness and query work?
3. **Hypotheses [H]**: H1 higher autocorrelation can make adjacent windows' normalized UPAA features more similar and narrow Block boxes; H2 this can yield tighter relative LB and higher pruning, but envelopes and threshold distributions may counteract; H3 latency may not track pruning if bound overhead dominates. All can be rejected.
4. **Difference**: controlled dependence, paired innovations and matched noise/query generation, unlike paper's heterogeneous dataset comparisons and default sensitivity sweeps. No new indexing algorithm.
5. **Method**: For seed s draw innovations ε~N(0,1). Generate stationary AR(1) `x0=ε0; xt=ρ*x_(t-1)+sqrt(1-ρ²)*εt` for ρ∈{0,0.7,0.95}; burn-in 256 fixed, truncate to same N=5000 (raise 20000 only pilot permits), 3 seeds {101,102,103}. Use same innovations for each ρ at each seed. Optional random-walk SYN reference not pooled as ρ=1 because nonstationary. Query source generated by independent innovation stream with same ρ, query length 48, 10 queries per seed; fixed K=1, length [32,64], m=8,W=8,H=8,ws=4. Record actual autocorrelation at lag1, mean/std, no forced global z normalization.
6. **Mathematical rationale**: `Cov(x_t,x_(t+h))=ρ^|h|` for stationary process with unit variance; local mean/feature correlation can affect extrema spread, but z-normalization and varying lengths may change direction. Gap bound decreases when box expands for a fixed query box; actual distribution of nearest distance τ changes too, so no theorem that ρ improves pruning.
7. **Implementation changes**: only synthetic generator AR(1), metrics sampler and config; add `extension.py`, `configs/distribution.json`, plot scripts; reuse same core index and queries.
8. **Baseline**: compare ρ=0 reference, every group with same method and optimized exhaustive; compare block vs flat envelope vs usi if present.
9. **Independent variables**: ρ (primary), seed (paired block factor), method (diagnostic). Do not sweep all W/H/m in this extension.
10. **Dependent variables**: block/envelope widths, candidate-to-bound ratio, pruning, exact count, median latency, build cost and index bytes.
11. **Controlled variables**: N, m, length range, W/H/ws, b, K, machine, thread, query seed design, repeats, float policy. Same candidate count across regimes.
12. **Metrics**: mean and median of `mean_j(U_j-L_j)` for real Block/Envelope boxes measured at build before discard; optional decoded symbolic widths (infinite endpoints count separately, do not average infinity); sample fixed 100 candidate IDs per query and each candidate's containing envelope, `tightness=LB_env/D` when D>1e-12, zero distance excluded and count recorded. Use per-length normalized q, conservative bound; no sampling in query timing. `pruned/C`, exact counts, conditional latency, logical bytes. Also report median kth D to contextualize thresholds.
13. **Ablation**: block vs sorted envelope on same grid; optional unsorted grouping only for extension if time and exact parity, not primary change. Plot seed-level paired Δρ vs ρ0, median and full seed range; 3 seeds not enough for strong significance claims. Optional Spearman correlation descriptive only.
14. **Correctness**: none of the methods changes candidate sets or bound definitions; verify all extension query top IDs vs exhaustive. Width sampler read-only; negative or >1 tightness beyond numerical allowance is bug, not data result.
15. **Expected findings [H]**: some smooth regimes may have narrower Block boxes or high pruning; envelope quantization, query spread and threshold can reverse trend; fixed logical index bytes may remain almost unchanged. These are hypotheses, not results.
16. **Failure cases**: near constants, random-walk nonstationarity, different realized query difficulties, no pruning due poor thresholds, 3 seeds variability, timing noise. Report no difference honestly; use widths and counts for explanation rather than optimizing ρ to get favorable plot.
17. **Estimated effort**: 1h generator +1h metrics +1h config/validation +1–2h run/plots +1h interpretation; 4–6 person-hours, unattended worker runtime separately budgeted within Day4. If time tight, use ρ={0,0.95}, 3 seeds, 10 queries, flat only.
18. **Acceptance**: dataset generation repeatable, ≥2 ρ and 3 seeds, same N and query design, baseline verification all, actual paired metrics CSV, width + pruning plot and limitation paragraph. No performance improvement threshold. RQ4 remains valid under negative findings.

## 15. Dataset Plan

### 15.1 Original paper dataset audit

[P] Paper §6.1.1 lists six datasets. Small dataset queries are selected original sequences, remaining sequences shuffled/concatenated; large dataset queries are random subsequences remolded to random lengths plus Gaussian noise. Paper does not specify all per-dataset file versions, channel mappings, concatenation order, noise σ, exact seeds or how 10M GAP/CAP points were produced. Do not fill these gaps by guessing. Access statuses below indicate page/metadata verified, not byte download tested.

| Dataset | Paper size / range / use | Source & format verified / plausible mapping | Availability and license |
|---|---|---|---|
| AGW | 370K target points; [32,385]; small real exact Top-1 | UCR/UEA AllGestureWiimote X/Y/Z family; 10 gestures, axis-specific acceleration; X page [R5a] confirms 300 train/700 test and ARFF padding; exact axis combination unknown | [V] archive and dataset download entry available; actual zip not retrieved; individual redistribution terms [U] |
| GMA | 170K; [80,360]; small real | GestureMidAirD1/D2/D3 family, Leap Motion trajectories; D1 [R5b] 208/130 records; actual selected dimension(s) unknown | [V] download entry; variable-length `.ts` preferred, avoid padded equal-length version; exact file and individual license [U] |
| PLAID | 340K; [200,684]; small real | UCR variant of Plug Load Appliance Identification Dataset (current/voltage, 30kHz); [R5c] 537/537 records, trailing NaN padding described; original waveform conversion [U] | [V] download entry; verify original license/derived-file terms before redistributing; binary archive untested |
| GAP | 10M; [256,512]; large real ED/DTW, topK/range/approx | UCI [R4] Individual Household Electric Power Consumption is strong source match (not verified exact artifact): 2,075,259 one-minute rows, 2006-12 to 2010-11; paper describes 2006–2008. Semicolon text `household_power_consumption.txt`, `Global_active_power` kW; missing ~1.25% | [V] UCI download 19.7 MB zip link, CC BY 4.0; fetching archive in research tool exceeded size cap; actual download pending Day1 |
| CAP | 10M; [256,512]; large real, topK/range/approx | PhysioNet CAP Sleep Database v1.0.0 [R6], EEG and other waveforms, EDF, annotations; exact EEG channel, patient subsets and preprocessing [U] | [V] dataset page, open access ODC Attribution v1.0 license; do not mix patient/record boundaries; not downloaded |
| SYN | 10M default; [256,512]; scale 1e5–1e9 (Fig12) | Gaussian random-walk cumulative sum (standard normal increments); original seed/file unavailable | [P] regenerate independently, `.npy` float64; team-generated source, record seed and formula |

For AGW/GMA/PLAID, UCR archive [R5] provides downloadable archive and UEA dataset listing; `.ts` supports unequal lengths; ARFF/TSV variants may pad missing values. Confirm actual files per dataset before coding parsers. The license of the archive site is not automatically the license for each dataset. Do not commit raw datasets when terms unclear. Public download link not proof of permission to redistribute. Paper's stock examples Fig1 are motivation, not the §6 benchmark datasets.

### 15.2 Tiered choices

- **Tier 1 mandatory**: `tiny_correctness` (N=0/1/2/5/17/64/128 etc; allow empty store, not empty record) with sinusoids, iid Gaussian, ramp/trend, random walk, repeated motifs, affine transformations, constants, near-constants, planted patterns at first/last legal index, scales generated with exact Def.4, known duplicates, noise 0/0.05/0.2 relative to source std. Test multi-series and missing-data split. `syn_rw` cumsum of Gaussian increments for formal benchmarks, not falsely called original binary.
- **Tier 2 mandatory real**: `gap_uci` from [R4], first N finite points in chronological contiguous segments (no global dropna concatenation), preserve all selected segment IDs, use `Global_active_power` only. For scalability use nested chronological prefixes, if total selected points differ due segment boundaries report effective C. Source dates and sampling are in manifest. Day1 if source unavailable, use [R7] UCI Appliances Energy Prediction `Appliances` column (19,735 10-min samples, CC BY 4.0, CSV). Label `appliances_uci` independent replacement; use N=5k/10k/19k; if only fallback works, never call it GAP. UCR archive is a second optional source if download/rights resolved; no need for CAP due EDF/dependencies and time. If all real sources blocked, request teammate download/transfer or instructor-approved alternative; report blocked P0 rather than fabricate.
- **Tier 3 optional**: user-supplied lawful public daily adjusted close CSV (ETF/index) with provider citation, as-of date and adjustment method. Use **log adjusted close** for shape search; log return is separate research target, not mix with price shapes. Positive price required, split ticker/time gaps, use trading calendar and independent `series_id`; no synthetic joining of stocks. Do not depend on yfinance/API access or license assumptions. No return prediction or backtest. Can show one top-K case if time and rights verified.

### 15.3 Data pipeline contract and provenance

`data/raw/<dataset>/<source file>` immutable, `data/processed/<dataset>/<version>/series_*.npy`, `data/manifests/<dataset>-<version>.json`, `data/queries/<workload>/q_*.npy` and query manifest. Raw files ignored; small synthetic fixtures committed. Manifest schema: `dataset_id,version,source_url,source_citation,license,download_utc,raw_sha256,processed_sha256,parser_git_commit,channel,units,sampling_interval,transform,series[{series_id,path,n,start_time,end_time,sha256}],total_points,missing_rows,split_count,seed,notes`. Version = source hash prefix + parser config hash; data paths relative, use SHA256 and check before benchmark. Download via urllib with retry bounded to 2 attempts, timeout 60s, atomic temp file and verify zip members (prevent path traversal). No guessed checksum; record actual downloaded bytes. On rerun use cached raw after checksum check. Parse date with explicit format day/month/year, preserve chronological rows; split on non-finite, duplicate/out-of-order timestamps or gaps, reject unclear records, log all. For fallback CSV parse `date`, `Appliances` with 10-min time step. Validate exact count, C formula, min/max/finite; no global normalization (window-specific).

**Workload generation**: master `numpy.random.Generator(PCG64(seed))`, avoid Python hash-derived seeds; formal seed 20261125, pilot 20261124, extension seeds 101–103, explicit query noise seed. For `core` use 20 fixed queries per dataset, source windows sampled uniformly over valid candidate IDs (sample length with documented distribution then valid start; not claim uniform over C unless weighted by count). Choose source lengths from range, rescale to 48 (or 47 for nondivisible tests) using Def.4, add Gaussian noise std=0.05×source std; record original candidate ID, source hash, query length, noise level, `self_match_possible=true` (paper-style remolded query). Add independent sinusoid/held-out temporal queries in tiny/extension. Source window is in search data intentionally for retrieval evaluation, not forecasting. Store query bytes and hash. Pilot/calibration use different seeds and not reused for final timing. For scale experiments create queries from common first 5k prefix or independent source and reuse same fixed query bytes across N; length-range sweeps reuse same q even if source length outside altered range (legal query length independent). Validate no NaN or invalid candidate boundaries. Log failures if a dataset cannot support all requested lengths.

## 16. Experimental Protocol

### 16.1 Paper comparison and local design

[P] Paper §6: Ubuntu 18.04.6 LTS 64-bit, Intel Xeon Gold 5215 @2.50GHz, text reports `multi 80 CPU`, 64GB RAM, 4TB Dell PERC H730P disk, C++ implementations. Do not infer minimum machine, exact core count or number of threads from this wording. Default W=0.1(hi-lo), H=16, ws=(hi-lo)/8, m=8; maxVisit=5. Their [256,512] range has 257 possible lengths; 10M points ~2.57B candidates by formula (paper describes ~2B). Fig5 parameters, Fig6 5% sampled m calibration, Table2 index details, Fig7 ED exact top1 / ST1 ST2 / cumulative build+20 queries, Fig8 DTW, Fig9 topK, Fig10 range, Fig11 approx recall, Fig12 scalability. Paper uses 100 queries for exact Top1 average. These are author results, not our measurements. Their speedups in §6.2 are against UCR-US/ULISSE; our local experiments cannot reproduce same numbers directly.

[D] Default local `N=5000` pilot / minimum, `20000` target if passes pilot, `50000` stretch scaling; `[32,64],m=8,W=8,H=8,ws=4,b=8,leaf=64,max_visit=5,K=1`. H and other params differ deliberately from paper (shorter lengths and compact local build). Optional paper-like `[256,512]` only N≤5000 and after pilot; no full factorial. Same index reused for K/query length sweeps (unless config range/m changes). Methods fixed before formal run; if MVR only substitute `envelope` as main and explicitly log.

### 16.2 Experiment matrix (one-factor-at-a-time, time-budgeted)

| ID | Purpose / paper figure | Dataset / N / configuration | Queries / repetitions / methods | Priority |
|---|---|---|---|---|
| E0 smoke | correctness | tiny N≤128, range [3,9], m=3; K=1/3/100 | 5 queries, all methods, oracle | P0 precondition |
| E1 pilot | cost calibration | SYN and GAP 1k then 5k, default | 5 queries, 1 repeat, exhaustive+envelope+usi if valid | P0, not formal |
| E2 core ED | Fig7a–f reduced-scale comparison | SYN/GAP 5k each; target 20k if E1 gates pass | 20 shared queries, K=1, 3 repeats; exhaustive vs main + flat diagnostic | P0 |
| E3 Top-K | Fig9 ED reduced | same SYN/GAP 5k; K=1 reused E2, K=10; K=25 optional | same 20 queries, 3 repeats, exhaustive/main | P0 for 1/10 |
| E4 scalability | Fig12 reduced | SYN N=1k,5k,20k,50k (optional 100k); fixed [32,64] | 10 shared queries, 2 repeats, exhaustive/main | P0 1k/5k, target 20k, P1 others |
| E5 length range | Fig10 reduced | GAP N=5k, [32,48],[32,64],[32,96], same q; rebuild | 10 queries, 2 repeats, exhaustive/main | P0 first 2, P1 third |
| E6 ablation | Fig7 ST1/ST2 & Table2 adapted; new decomposition | SYN/GAP N=5k fixed | 10 queries, 2 repeats, exhaustive/pair/block/envelope/usi; enhanced if available | P0 baseline/block/env, target all available |
| E7 parameter sensitivity | Fig5/6 reduced | SYN 5k, vary only m={4,8,12,16}, or W={4,8,16}; other defaults | 10 queries, 2 repeats, main only + baseline cached with exact same q | P1 choose one axis; H/ws optional later |
| E8 query length | independent | SYN 5k, q length 24/48/80, generated from same source patterns | 10 queries, 2 repeats, exhaustive/main | P1 |
| E9 distribution | independent RQ4 §14 | AR(1) N=5k, 3 rho ×3 seed | 10 per seed, 2 repeats, exhaustive+block+main | P0 minimal 2 rho, P1 full |
| E10 illustrative matches | Fig1-inspired visualization | one real query from E2 | show actual K=3 or 5, verify brute force, plot q scaled to each result | P0 |
| E11 paper-like longer | [256,512], m=8, H=16, W=26, ws=32 | SYN N=1k/5k only | 5 queries 1 repeat | P2 only |

Run order E0→E1→E2(5k)→E3→E6→E9 minimal→E4/E5 min→E10→target scales→P1. E2 20 queries is basis for median/p95; p95 at n=20 is unstable (nearest-rank, one/two points), label exploratory; prefer 100 queries only if budget, otherwise report median and range. Repeated runs of same queries not independent queries; calculate per-query median of repeats then median/p95 across distinct q. Report sample size and repeat count; do not present p95 for 5/10 queries as robust. E4/E5 reuse E2 rows only when all config/query/repeat keys match, otherwise run new rows. Total formal wall-clock budget 4 hours on Day4 + up to 2h Day5 repair; estimated, not promise. Before scheduling compute projected durations from measured E1 (build + methods×queries×repeats), reserve E2/E3/E6/E9/E10 first, cap each configuration and log skipped. No waiting for huge run at expense of report/video.

### 16.3 Fair benchmark protocol

1. Record clean commit, dirty flag, config hash, data/query hashes, CPU/OS/RAM/free RAM, Python/library versions, thread environment, power mode, date, process ID. Choose a single primary Windows or WSL machine; not compare mixed environments. Close avoidable apps, use plugged-in, no concurrent benchmark runs, no GPU. Record background load if unusual.
2. Fixed `float64` / canonical kernel / interval policy for all methods, same C, Q, length range, m when applicable, tie, K; disable any approximate stopping for formal exact methods. All optimized methods use identical JIT compilation settings, no intentional slow baseline. Same input loaded into memory before timers; baseline allowed efficient streaming and query cache.
3. Worker fresh process per method/config/repetition of workload; preload dataset; run **separate** small warm-up fixture (representative length/kernel signatures) for JIT; capture `jit_warmup_ms` and first-run end-to-end separately. Warm-up must not pre-build formal index. Set threads 1 before imports. Build timer includes all feature generation, grouping, symbolic conversion, sorting, tree, cleanup; exclude disk download and JIT precompile but record separately. Baseline build=0 (no index), data load separately. Query timer includes query scaling/normalization/cache creation, heap, all lower bound evaluations, raw reads, result creation; excludes plotting, correctness comparison, logs and sampled diagnostics. Optional `prepare_query_ms` and `search_ms` instrumentation reported, not compare search-only with inclusive total.
4. Use `time.perf_counter_ns`; collect ms in raw CSV; warm steady-state repetitions each 2/3 per workload, rotating method order deterministically by repeat and query order fixed/rotated from recorded seed. Cold first-run costs reported separately (not claim cold OS cache without clearing). Peak RSS sampled by parent psutil every 50ms including children; sample may miss short peaks, label sampled; phase RSS baseline, build/query peaks and overall process peak. For performance sampling overhead same across methods. Index size = sum unique array `.nbytes` + separately documented Python object overhead estimate; raw data excluded from index bytes, include in RSS. Report bytes and MiB, not paper MB unit equivalence.
5. Count C, evaluated, distinct pruned, layer breakdown, nodes/leaf/envelopes visited; assert accounting in every successful exact row. `speedup=median_paired_exhaustive_ms/median_paired_method_ms` computed as ratio of matched-query medians, state definition; optional median of per-query ratios separate. `pruning_ratio=(C-exact_evaluated)/C`; if distance computed as diagnostic outside timer don't count query candidate stats. No speedup for timeout or not_verified. Cumulative cost `build_ms + sum(query_ms)` vs baseline sum for matched sequence of q; amortization q* = build/(baseline median−indexed median) only when positive, estimate not actual crossing. No claims of I/O benefit for in-memory.
6. Timeout/abort §17; each raw attempt preserved, even failures. Do not remove slow outliers; failed config excluded from comparison with explicit status, reruns new attempt IDs. No cherry-picking seeds or re-running until desirable result. Report qualitative mismatch with paper (smaller data, Python/Numba, simplified builder/tree, different baselines, data preprocessing). Negative or slower results acceptable.

### 16.4 Result schema and output pipeline

`results/formal/<id>/config.json`, `environment.json`, `manifest.json`, `builds.csv`, `queries.csv`, `matches.csv`, `diagnostics.csv`, `status.jsonl`, `summary.csv`; `figures/<id>/` auto-generated. ID `UTCtimestamp_commitshort_configsha8`, append attempt UUID/integer; no overwrite. `results/pilot` and `tests/fixtures` never mixed with formal. `queries.csv` mandatory fields:

```text
experiment_id,attempt_id,timestamp_utc,git_commit,algorithm_version,method,
dataset_id,dataset_hash,n_total,series_count,query_id,query_hash,seed,repeat,
lo,hi,query_length,k,m,W,H,ws,sax_bits,leaf_capacity,max_visit,
build_id,query_ms,prepare_query_ms,search_ms,peak_rss_bytes,index_bytes,
total_candidates,exact_evaluated,pruned_pair,pruned_block,pruned_env,pruned_node,
pruned_start,pruned_total,pruning_ratio,visited_nodes,visited_leaves,visited_envelopes,
bound_calls,uncertified_fallbacks,correctness_status,is_exact,status,timeout,reason
```

`builds.csv`: id/config/dataset/method/attempt/seed, build_ms, load_ms, jit_warmup_ms, C/B/E/V, index_bytes, temporary_array_bytes_est, RSS before/peak/after, status, reason. `matches.csv`: query row key, rank,distance,series_id,start,length, canonical match hash. `diagnostics.csv`: extension rho/seed/widths/actual ACF/tightness sample IDs + lower-bound/distance; finite values or explicit null. Use null for unavailable fields, not zero; status one of `ok,error,timeout,oom_guard,skipped`, correctness `pass,fail,not_verified`, error traceback and elapsed until termination in status.jsonl. CSV numeric full precision (round only chart labels), UTF-8, schema version, config hash. Supervisor persists completed row immediately; interrupted attempts still produce status. No synthetic results in formal. `summary.csv` regenerated from raw; plotting logs input hash, filtering reason and N. All formal plots have dataset, method, config, units, n; annotate missing timeout points rather than interpolate.

### 16.5 Figure checklist

| Figure | Data / interpretation | Classification |
|---|---|---|
| F1 query time median/mean (+ p95 if n adequate) | E2 exhaustive vs main; same axes, error range/repeats; correct IDs | Fig7 reduced |
| F2 N vs query/build time | E4, log axis only if meaningful; show gaps/timeouts | Fig12 reduced |
| F3 length range vs latency/prune | E5; C as secondary table | Fig10 reduced |
| F4 logical index bytes + build time | E6/E4, B/E/V; no disk I/O | Table2/Fig5 adapted |
| F5 pruning ratio stacked by nonoverlap ST1/ST2 | E6; denominator C; stage2 zero if not implemented | Fig7 adapted |
| F6 ablation latency/bytes/candidates | E6; note grouped/quantized confound | independent |
| F7 distribution width, tightness, pruning vs rho | E9 paired seeds and range | independent |
| F8 Top-K shape retrieval | E10 normalized scaled query and result (one panel per actual l), series/time/length/d | illustrative, Fig1-inspired |

Optional F9 Top-K K sensitivity and cumulative time; report E3 table even if F9 not drawn. F1–F8 can combine panels; not all mandatory full scale. Do not include hypothetical numbers or hand-drawn results. Figures drawn only after actual experiment success; otherwise state missing evidence.

### 16.6 Planned CLI and config

After modules implemented, commands from project root (`python` means venv interpreter). These are interface contracts, not claims of existing files.

```bash
python scripts/generate_synthetic.py --kind random_walk --n 20000 --seed 20261125 --out data/processed/syn_rw
python scripts/fetch_gap.py --out data/raw/gap_uci
python scripts/prepare_data.py --dataset gap_uci --raw data/raw/gap_uci --max-points 20000 --out data/processed/gap_uci
python scripts/generate_queries.py --manifest data/manifests/gap_uci.json --lo 32 --hi 64 --query-length 48 --count 20 --seed 20261125 --noise 0.05 --out data/queries/gap_core
python -m civet.cli --help
python -m pytest -q
python -m civet.cli validate --config configs/smoke.json
python -m civet.cli bench --config configs/smoke.json --out results/pilot
python -m civet.cli bench --config configs/core.json --out results/formal
python -m civet.cli bench --config configs/ablation.json --out results/formal
python -m civet.cli bench --config configs/scalability.json --out results/formal
python -m civet.cli extension --config configs/distribution.json --out results/formal
python -m civet.cli plot --result-dir results/formal/<experiment_id> --out figures/<experiment_id>
```

Manifest generation writes canonical `data/manifests/<dataset>.json` pointing to immutable versioned files (also versioned manifest); config validates existence and hash. `<experiment_id>` is a placeholder; replace with actual ID, never run literally. CLI `validate` checks configuration and runs tiny oracle parity; `bench` calls worker, captures status; `extension` expands rho/seed config; `plot` read only. For MVR, set method `envelope` and update config, not pretend usi works. Example **planned** config (no results):

```json
{
  "schema_version": 1,
  "dataset_manifest": "data/manifests/gap_uci.json",
  "query_manifest": "data/queries/gap_core/manifest.json",
  "n_limit": 5000,
  "lengths": {"lo": 32, "hi": 64},
  "index": {"m": 8, "W": 8, "H": 8, "ws": 4, "sax_bits": 8, "leaf_capacity": 64},
  "search": {"k": 1, "max_visit": 5, "certified_pruning": true, "enhanced_filter": false},
  "methods": ["exhaustive", "envelope", "usi"],
  "seed": 20261125,
  "repeats": 3,
  "threads": 1,
  "query_timeout_s": 60,
  "build_timeout_s": 300,
  "worker_timeout_s": 1200,
  "rss_soft_mib": 4096,
  "rss_hard_mib": 6144
}
```

`n_limit` takes deterministic prefix of manifest segments; ensure query set generated from common prefix or mark source outside target. For full matrix use repeated config records with overrides, not implicit cartesian. `--out` parent folder, runner creates unique ID. For one run `bench` returns nonzero if any mandatory failed, but keep results; optional skip status not hidden.

## 17. Hardware and Resource Budget

### 17.1 Device and assumptions

User-provided HP ZBook Power G9, Intel i7-12700H 14 physical/20 logical, 32GB DDR5 4800, RTX A1000 Laptop GPU, ~1TB NVMe, Windows 11, virtualization enabled, WSL2 unconfirmed. Background ~18GB, available ~13GB at screenshot time; these are snapshot not guaranteed. Paper machine described §16.1 is not minimum requirement. No CUDA, paid cloud or multi-thread need. Device CPU topology and thermal throttling can affect timing; record actual system during runs. All figures in this section are mathematical estimates, not measured RSS/time.

### 17.2 Candidate and memory estimates

For single sequence with lo=32,hi=64,R=33,m=8,W=8,H=8,ws=4: `C=33*(N-47)`; B upper bound `ceil((N-31)/8)*ceil(33/8)`; E upper bound ceil(B/4). A forbidden fully materialized C×average_l float64 window array would use ~384C bytes; per-candidate lower+upper UPAA ~128C; raw ~8N. Block temp arrays approximate 128B bounds + 24B refs + 8B count + 16B key = 176 bytes/block (before Python/list/argsort temporaries). Compact envelope array bytes estimate `32*B + 48*E + 8` (block coords/count, offsets/count/min length/sequential ids, 16 symbols per env, final offset), tree overhead additional V and Python objects. Do not equate analytical payload with process peak.

| N points | C | Forbidden copied windows (MiB, approx) | B upper | E upper | Block payload temp (MiB) | Compact env payload (MiB) |
|---:|---:|---:|---:|---:|---:|---:|
| 1,000 | 31,449 | 11.5 | 610 | 153 | 0.10 | 0.026 |
| 5,000 | 163,449 | 59.9 | 3,110 | 778 | 0.52 | 0.131 |
| 20,000 | 658,449 | 241.1 | 12,485 | 3,122 | 2.10 | 0.524 |
| 50,000 | 1,648,449 | 603.7 | 31,235 | 7,809 | 5.24 | 1.31 |
| 100,000 | 3,298,449 | 1,207.9 | 62,485 | 15,622 | 10.49 | 2.62 |

Actual B excludes empty boundary blocks; memory includes array headers, sorting order/permutation, duplicate buffers during build, query cache, heaps, Python interpreter, JIT LLVM, loaded raw CSV/parsing, allocator fragmentation, library cache and OS page cache. For [256,512] at N=5000, C=257*(5001-384)=1,186,569; hypothetical copied windows average 384 points ~3.4 GiB, compute work ~456M point operations before constants; don't allocate. Raw data at 50k = ~0.38 MiB. Query z cache default 33*48*8=12,672 bytes plus features ~4.2KB, tiny; hi=512 and larger R still manageable. Build workspace ideally O(hi+m) per active window; sequential 1 worker; Python per-candidate objects prohibited. For scale-up estimate all temporary buffers using measured `rss_peak - rss_before` and index bytes separately; a small persistent index does not imply cheap build.

### 17.3 Limits and scale gates

| Budget | Policy |
|---|---|
| machine available RAM | before run require ≥8 GiB available, abort/scale down if less; keep ≥3 GiB available OS headroom during run |
| worker memory | soft RSS 4 GiB or available RAM <4 GiB: stop scheduling scale increases; hard 6 GiB or available RAM <3 GiB: terminate worker, status oom_guard; include children; measure every 50ms best effort (not hard OS guarantee) |
| time | query 60s hard watchdog, build 300s, per-worker 1200s, formal total 4h Day4; extension minimal ≤45min target, overall reserves; status reason preserved |
| disk | raw download under 1GB default, results/figures under 1GB, keep ≥10GB free; avoid huge candidate arrays and unnecessary copies |
| candidate cap | P0 C≤2,000,000 per dataset/config (50k default meets); 100k only P1 with approved cap 4M after pilot; preflight count before allocating |
| CPU | 1 worker at a time, all math threads 1, no background benchmarking while others run CPU-intensive tests on same device |

Parent supervisor subprocess with Windows spawn (`if __name__ == '__main__'`), progress phase messages (`build_start`, `query_start`...), monotonic deadlines per phase; `terminate`, wait 3s, kill if needed, persist last status. No asynchronous future promise; runner itself may run on user machine with logs. If build >60s or median query >2s at 5k pilot, project wall-clock estimate using measured worst scaling and keep only 5k/1k levels, reduce query repeats only for optional axes, preserve mandatory 20 query core if feasible; if not, document sample count and p95 restriction. Growth from 5k→20k→50k only when projected next build <240s, each query <45s, RSS <3GiB, total time budget permits; use measured linear/extrapolated upper estimate with ×2 safety factor, no assumed speed. Stop on failed correctness. If 5k fails, 1k/2k both real and SYN, no changes to mathematical definition. No need for ten-million or billion point run.

## 18. Day-by-Day Development Schedule

Plan assumption: 4 members × 6–8 productive hours/day. Parallel development, 15min standup + 30min review daily; actual available time must be confirmed. Do not attempt all P1 tasks. Code freeze end Day3, experiment config freeze early Day4, release freeze Day5. Time estimates include local active work and review, not unlimited machine runtime. Day1 split early oracle vs other core branches; report drafting starts Day1.

| Day | Goals / prerequisites | Parallel assignments (approx active hours per member) | Files, tests, Cursor order | Checkpoint / DoD / Go-No-Go / fallback |
|---|---|---|---|---|
| 1 | paper + environment + API + trustworthy oracle; prerequisites: PDF, Python, teammates | A: PAPER-001/API-001 + MATH-001 first pass (~7–8h); B: DATA-001 + BASELINE-001 independent oracle delegated by A + UPAA examples (~6–7h); C: BASELINE-002 scaffolding after kernel + heap tests (~5–7h); D: ENV-001, DATA-002/003 real download, manifest (~7–8h). A/B jointly review math; A remains accountable for oracle, B writes independent code; report overview draft | types,data,distance,oracle,baseline,tests, sources/math, config, environment; order environment/API→oracle+kernel separately→parity; P0 | `d1-math-oracle` commit/tag; tiny baseline trustworthy by end Day1 or early Day2, clean venv + real source cached or fallback selected. If JIT failed use Python all methods. If exact distance unresolved, stop index pruning until fixed. |
| 2 | correct UPAA and compact grouping, prerequisites D1 contracts | A: UPAA-002 numeric audit 4h + finish optimized baseline/review 2–3h; B: UPAA-001 3h + INDEX-001 4h; C: INDEX-002 delegated from B (2h), SEARCH-001 heap/scan prep (3h), tests (1h); D: DATA-004 and EXP-001 harness start, report methods outline (~7h). B/C freeze Envelope table, C writes SAX file exclusively | upaa,bounds,blocks,sax,baseline,query manifests,bench; interval tests, pair LB, grid coverage; then INDEX-003 starts if time | `d2-blocks-bounds`; no bound overshoot, no candidate missing. If interval slow shrink N, not unsafe optimization. If envelope not complete D2, first D3 task. |
| 3 | runnable MVR early, target USI by freeze; prerequisites compact blocks and audited bounds | B: INDEX-003 then INDEX-004 (~7–8h); C: SEARCH-001 integrate with B early then SEARCH-002 (~7–8h); A: TEST-001 pair/envelope/search audit, assist C on distinct test files (~6–7h); D: EXP-001 complete, E0/E1 pilot, write experimental setup (~6–7h). A/B review static tree proof, D validates CLI | envelopes,usi,search,tests/bench, smoke configs; flat exact first then tree; run 200 workloads + bounds audit | `d3-core-freeze`; by midday flat exact vs optimized exhaustive; end day USI parity or downgrade explicitly to MVR. If not even flat correct, prioritize repair, not performance/extension. Record selected method config and missing contributions. |
| 4 | formal E2/E3/E6/E9 minimum, scaling, freeze core; prerequisite TEST-001 passed | D: EXP-002/EXT-001 runner and data (~7–8h); C: EXP-003 ablation, extension diagnostic sample (~6–7h); A: correctness audit, report equations/limitations, optional FILTER-001 only if E2/E3 scheduled and freeze branch separate (~6–7h); B: EXP-004 plots with D, README and index report (~6–7h). Only D schedules primary machine runs; others analyze output or write docs | core/ablation/scalability/distribution configs, results/formal, figures, report. First E1 gate then actual runs §16; no core changes unless bug (new version and rerun affected data) | `d4-results-freeze`; real+SYN core, exact K=1/10, ablation, extension minimal evidence; no-go scale if budget/timeout; trim axes rather than fabricate, preserve failures. |
| 5 | complete submission-ready package; prerequisite valid core and actual data | A: DOC-002 English report finalize, proof and paper comparison (~7h); B: DOC-001 clean clone smoke, index figures and README (~6h); C: DOC-003 script/demo/record/upload and peer review (~6–7h); D: DOC-004 final audit, link tests, results/figure regeneration, final PDF packaging (~6–7h). All contribute actual role statements, peer review, confirm instructor requirements. | README, report.md→XXXX-report.pdf, video_script, contributions, links; full pytest and smoke; verify PDF and URL in independent browser; Git tag | `v1.0-course` final release, no optional pending dependencies. If extension incomplete report exact attempted/blocked, do not falsely claim finished. No new core feature late. Target complete at least several hours before actual deadline; no invented date. |
| 6 | optional buffer only, if deadline permits and Day5 package retained | Fix correctness/links/reproducibility first. Each member 0–6h as available; optional P1 Algorithm2 or more experiments only if separate branch and all gates rerun. | `fix/*` branch, logs, affected tests, report update only with actual new evidence | `v1.0.1-course` only if improvement verified and allowed; otherwise submit Day5 stable package. No requirement to implement DTW or GUI. |

Daily timebox handling: 2h blocks, PR review within same day; if task slips >2h report to integrator and activate fallback. On Day1 B's independent oracle and C's baseline are delegated writing owners, A approves mathematics; on Day2 C owns sax.py, B owns blocks/upaa/envelopes; freeze contracts mean one owner per file. Task estimates §12 are active subtasks; daily schedule includes review and asynchronous machine waiting replaced by other useful work. Every daily DoD includes runnable commit, test log, current risk list, next tasks. If only four members, use single code owner per branch; D can prefetch data while others develop.

## 19. Team Collaboration

### 19.1 Four-member default

| Role | Owner responsibilities | Reviewer | Dependencies / evidence |
|---|---|---|---|
| A Math & integration lead | PAPER/API/MATH/BASELINE ownership, bounds, optional filter, correctness policy, report lead | B for paper/math; C for bounds; D for environment | approved definitions, canonical kernel, baseline parity, deviation log, merge decisions |
| B Representation & index | DATA store, UPAA, Block, Envelope, USI, README, diagrams | A for math, C for index | immutable API, exact partition, containment and bytes, tree proof |
| C Search & verification | SAX implementation delegated from B, optimized baseline writing delegated from A, TopK/refinement, instrumentation, tests, ablation, video lead | A for correctness, B for tree/search | exact results and accounting, no duplicate seed/refinement, recorded demo |
| D Data & experiment | ENV, synthetic/real/queries, harness, supervisor, configs, extension, plots, final audit | C for benchmark, A for claims, B for data pipeline | dataset provenance, actual logs, paired comparison, submission links |

Review assignments use task IDs: A↔B PAPER/MATH/UPAA/INDEX, C reviews DATA/EXP contracts, D reviews documentation and sources, A+C co-sign TEST-001; B reviews SEARCH/heap, D reviews DOC-001/003 links, A reviews DOC-004. For each PR include task ID, owner, reviewer, dependencies, acceptance commands and output. If 5 people: E takes EXP-003/004, EXT-001 and research report figures; D focuses data/bench/ops, C focuses search/testing. If 6: F takes independent oracle and adversarial testing / correctness audit + video, A focuses math/review; E same as 5. No invented actual member skills or identities; assign after team discussion.

### 19.2 Git workflow and contribution tracking

- `main` protected stable; `feat/<task-id>-short` from latest main, merge via reviewed PR (squash with task ID or preserve commits if contribution tracking desired). One file owner at a time; no parallel agent edits to shared types/search without explicit ownership handoff. `fix/<id>` for bugs; optional work isolated after freeze. Integrator resolves conflicts only with owners present.
- PR template: objective, paper refs, changed files/API, tests and commands, actual results, resource impact, remaining risks, sources/licenses. A approves mathematics and public API, C approves exactness, D approves benchmark comparability. CI local Windows smoke acceptable; optional GitHub Actions Python 3.11 test (no downloading large data) if free and time permits. Never merge failed required tests.
- Commit messages `UPAA-001: implement integer uniform segmentation`; tags daily §18. Record `docs/progress.md`: task status, SHA, actual test summary, blockers, next action; `docs/decisions.md`: date, problem, alternatives, rationale, approval, effect on experiments; `docs/contributions.md`: actual individual tasks, PRs/reviews, writing/video/experiments, hours if tracked. Course Contribution Statement derived from real records, never preassign percentages or claim AI-generated code as personal work without policy-compliant disclosure.
- Style: snake_case functions/files, PascalCase dataclasses, `float64`/`int64`/`uint8` explicit, type hints public APIs, docstrings cite paper equation and pre/postconditions, no unnamed magic constants. Keep canonical math in one module, independent oracle intentionally separate. No uncontrolled global random, `print` only CLI; structured `logging` for worker phases. Do not suppress warnings globally. Handle `ValueError` input, `NumericalError`, `TimeoutError`, `MemoryBudgetExceeded` explicitly; no bare catch that returns empty exact results. Logging no raw private paths/tokens; config JSON validate required fields; versions freeze. Tests tiny and deterministic, regression fixtures for every discovered math bug.

## 20. Cursor Agent Instructions

### 20.1 Root rules (copy compact summary into planned AGENTS.md)

1. Read `CIVET_PROJECT_SPEC.md`, task card §12, related Paper section in local `references/CIVET.pdf`, ADR and progress before any code change. If PDF missing, use DOI/reference link and ask human for access; do not invent formulas. Treat original paper as math authority; project deviations explicit.
2. One Task ID, one independently verifiable patch; no generating whole repo. State objective, paper reference, API, pre/postconditions, tests and touched files before implementation. Check dependencies and file ownership. Keep out-of-scope and P2 inactive.
3. No silent changes to formula, scale direction/order, normalization, length factor, candidate definition, UPAA partition, bounds, tie handling or public API. Important changes require human approval and ADR. Do not use ordinary PAA as UPAA, approximate search as exact, unproven pruning, or hardcoded expected output in production.
4. Implement independent oracle and compare full IDs/order, not only distance. Run tests actually; report command, exit status, counts, failing examples, environment and remaining questions. Running code ≠ correct algorithm. Do not remove tests, loosen tolerances to hide failure, suppress errors, drop candidates, fake results or benchmark. Failing tests block merge. If unsure, disable pruning and record, do not claim exactness for unsupported paths.
5. Never copy/translate author's GPL source as original. Cite paper equations, external resources and library license in `docs/sources.md`. No credential upload, no automatic destructive command, no large download without budget; original script `rm -rf` not executed. Respect course AI-use policy and document human contributions.
6. Enforce §7 numerical contract, §16 fair comparison and §17 limits. Do not allocate candidate matrices or Python object per candidate. Do not tune on formal results, modify raw CSV, cherry-pick or invent performance. Only generate plots from real raw data; preserve error/timeout statuses.
7. End each task: tests plus actual output, summary of modifications/complexity, unresolved issues, update progress/decisions/sources, suggest commit message and next task but do not commit/push/delete without team's workflow permission. If tool unavailable, state not run; never claim test success.

Human approval triggers: distance/normalization semantics, public API, numeric safety guard, pruning/early stop, dataset/seed changes after freeze, new dependency, time/memory cap increase, new optimization kernel, MVR/target label, final submission. Agent may propose, not self-authorize. Use Cursor Project Rules `.cursor/rules/` only if installed version supports and team wants; AGENTS.md is generic explicit file and does not rely on a specific Cursor version's automatic ingestion. In each new chat explicitly reference @CIVET_PROJECT_SPEC.md.

### 20.2 Ready-to-paste prompts

Each prompt below is a separate Cursor session template; run in order appropriate to dependencies. All require actual evidence and unresolved issues, not fake logs.

**Prompt 1 — Project Initialization**
```text
Read @CIVET_PROJECT_SPEC.md §§1,9–12,17–20; task ENV-001 and API-001 only. Check Python 3.11 and project state. Propose minimal pyproject/src/tests/configs layout, AGENTS.md and lock strategy. Do not implement algorithms. Create only agreed files, verify venv/imports/pip check, test Numba nextafter/ldexp and deterministic no-fastmath behavior, run pytest smoke. Show exact commands, exit codes, actual versions and unresolved issues; update docs/progress.md and decisions.md. Ask human before changing dependency versions or API.
```

**Prompt 2 — Paper Understanding**
```text
Task PAPER-001; read @CIVET_PROJECT_SPEC.md §5, §7 and original references/CIVET.pdf §§2–6. Produce a short equation/definition/algorithm map in docs/math.md with page references and known ambiguities. Verify Definition4 ceil, Definition6 sqrt(length), Definition7 floor, Eq15/16/22 and Algorithm1/2. Check repo URLs/README/license if network permitted, record exact availability, no source copying or execution of destructive script. Run any existing smoke tests or explicitly report unavailable tests; show actual outputs and unresolved source gaps. Do not implement whole project.
```

**Prompt 3 — Mathematical Specification**
```text
Tasks MATH-001 and UPAA-002, one at a time; read §§7.1–7.9,11–13 and paper Def4–8, Thm1–3. Before coding derive canonical distance, outward interval and guard rationale, test hand examples and adversarial inputs. Preserve public API and independent oracle separation; ask human for any formula or numeric-policy change. Implement only current task, run targeted pytest and independent high-precision checks, show actual commands/results/failures and update ADR/progress. Never mark unsafe pruning exact.
```

**Prompt 4 — Day 1 Development**
```text
Read §§7,11–13,15,18 Day1. Pick assigned Task ID from API-001/DATA-001/MATH-001/BASELINE-001/BASELINE-002/DATA-002/DATA-003; check dependencies. Implement one task and stop after tests. Oracle must use independent enumeration, scaling and norm; compare canonical kernel on hand examples, constants, nondivisible lengths, extremes. For data task preserve segment boundaries and real SHA. Run actual relevant pytest, report command/status/results and blockers; update progress. No index before approved math.
```

**Prompt 5 — Day 2 Development**
```text
Read §§7.3–7.5,8.2–8.3,11–13,18 Day2 and paper §§3–4. Work on one assigned UPAA-001/UPAA-002/INDEX-001/INDEX-002/INDEX-003 task after deps. Use integer floor UniSeg, outward bounds, grid clipping, invSAX MSB interleave; never store all windows. Run targeted tests plus property tests for coverage, containment and paper bit examples. Report actual test output, memory estimates vs measurements and open issues; update task progress. Keep API frozen; no unverified pruning.
```

**Prompt 6 — Day 3 Development**
```text
Read §§7.7,8.3–8.5,11–13,18 Day3, paper §4.3/§5.1–5.2. Pick SEARCH-001, INDEX-004, SEARCH-002 or TEST-001 per ownership. Make flat exact work first; target static iSAX prefix tree and min-heap seed plus full refinement. Compare K=1/3/10/>C, max_visit=0/1/5/None with exhaustive, tie ordering, candidate counts, full descendant coverage. Run actual targeted and end-to-end pytest; show results, failing fixtures and unresolved issues. If tree gate fails propose explicit MVR downgrade, not false claim. Update decisions/progress.
```

**Prompt 7 — Day 4 Experiment**
```text
Read §§13–17,18 Day4; choose EXP-001/002/003/004 or EXT-001 assigned. Verify core commit/tests, config/data/query hashes and hardware. Run pilot, enforce RSS/time limits, use same optimized kernel and query set, log errors/timeouts. Schedule E2/E3/E6/E9 minimum before scale; use real CSV only. Generate figures automatically, compare exact IDs, report actual runtime and counts with uncertainty; no claims of paper speedup or fake values. Show commands, exit codes, raw file paths and unresolved issues; update progress.
```

**Prompt 8 — Day 5 Delivery**
```text
Read §§3,18–19,21,23; assigned DOC-001/002/003/004. Verify actual Git SHA, clean-clone instructions, run full pytest and smoke, rebuild plots from raw. Draft English report with nine required headings, actual member contributions and limitations; do not invent URLs, names, results, or finished features. Provide 5–8 min video script using actual commands and evidence, check accessible links and PDF filename. Report real test output and missing deliverables; update checklist/progress. Do not claim submission without human confirmation.
```

**Prompt 9 — Code Review**
```text
Review one PR/task against §§7–13,19–20 and cited paper. Do not edit initially. Check math/API, candidate enumeration, no duplicate ID, finite/constant behavior, interval safety, heap tie, ownership, memory and external license. Run relevant tests yourself; report issues by severity and file/line, actual command/output, unresolved questions. Require fixes for unsafe prune or fake tests; no broad refactor. Record review in progress.
```

**Prompt 10 — Correctness Audit**
```text
Task TEST-001; read §7 and §13, original paper Def4–8, Eq15/22/25, Algorithms1/2. Independently enumerate tiny candidates and high precision z/ED, verify every bound on every represented member, test odd lengths, constants, near ties, tail blocks, multiseries and K>C. Verify canonical IDs/order in all modes and max_visit settings, accounting and interval guards. Actually run pytest with seeds, save smallest failures, report exact counts and unresolved proofs. No lowering assertions or hiding failures; disable unsafe path and notify human.
```

**Prompt 11 — Benchmark Audit**
```text
Tasks EXP-001/002/003/004; read §§13,16,17. Audit config hashes, identical data/query/K/lengths/kernel, same OS/threads, warmup separation, inclusive timing, build/space/RSS, exact parity, status/timeouts and no cherry-picking. Run actual smoke or reaggregation from raw, compare summary and plots, show commands/output and discrepancies. Never fabricate data or overwrite raw; note unresolved fairness limitations.
```

**Prompt 12 — Final Project Audit**
```text
Task DOC-004; read entire spec with focus §§3,6,18,21–23. Check chosen MVR/Target label against actual modules, trace every claim to paper or real artifacts, run clean clone installation/full pytest/smoke if accessible, verify real-data provenance, contribution statement, report nine sections, video length and public links. Mark checklist only with evidence, list blockers and exact test results. Do not invent course number or submit without human action. Update decisions/progress and recommend release SHA.
```

## 21. Report and Video Guidelines

### 21.1 English report (50%)

Suggested English title *Independent Reimplementation and Evaluation of CIVET for Variable-Length Time-Series Subsequence Matching*. If MVR, use *A CIVET-Inspired Compact Envelope Index ...* instead. No strict page limit provided; propose ~8–12 pages excluding references/appendices if instructor permits, prioritize evidence rather than length. Report source `docs/report.md` or team-approved LaTeX; output `XXXX-report.pdf`. Write narrative in English, not copy this planning document verbatim. Use original diagrams, properly attributed paper formulas, original generated figures. All numbers in results must trace to raw CSV and commit.

| Required section | Purpose / technical content | Equations / paper references / evidence | Limitations or caveats |
|---|---|---|---|
| 1 Group Information | name and undergraduate major for each of 4–6 actual members, course identifier | verified by each member | placeholders removed at submission |
| 2 Contribution Statement | who actually did math, implementation, reviews, experiments, report/video | PR/SHA/task records, actual effort if useful | no fabricated percentages; policy-compliant AI disclosure |
| 3 Project Overview | problem, motivation, paper authors/venue/DOI, global scaling and normalization, RQ1–4 | Def.6, Problem1, Fig1 context; own illustration | no prediction claims, scope ED only unless actual DTW |
| 4 Technical Design | architecture, data flow, tech stack, exact/approx distinction; deviations | Fig2–4 and §4; own system diagram, pseudocode build and search | static tree vs dynamic, memory vs disk, original C++ vs local Numba, MVR label if needed |
| 5 Algorithm/System Implementation | scale, norm, UniSeg, UPAA proof, Block/Env, invSAX, node bound, heap/refinement, optional start filter | Def4–10, Eq.2–5/10–16/22, Thm3, Alg1; optional Eq.23–26/Alg2 only if implemented; containment and no false dismissal proof; tests table | const policy, floating precision, deterministic ties, builder complexity, exact implemented subset |
| 6 Evaluation and Results | environment, datasets, query generation, methods, protocol, correctness, efficiency, scalability, ablation, RQ4 | F1–F8, E3 table, sample counts, C/B/E/V, index build vs query, ST1/ST2, actual CSV hashes, source comparison Fig5–12 | speedups vs local baseline only; sample limitations, failures/negative results, no paper disk claims, no original full reproduction |
| 7 Challenges and Lessons Learned | debugging, ambiguity, trade-offs, project risks, what failed/changed and why | ADR, regression failures, time/memory decisions, actual bottlenecks | distinguish hypotheses, observed evidence, limitations and future work |
| 8 References | original paper full citation, inherited techniques, dataset citations/licenses, artifact source and code/library credits | §25 and docs/sources.md, numbered citations | original artifact access limitations and paper-only derivations disclosed |
| 9 Links to Deliverables | accessible repository release SHA/tag, video URL | actual links tested in independent account/window, run instructions | no placeholder links final |

Use a concise deviations table in §4/5 of report: component / original CIVET / ours / evidence / impact. Distinguish Original CIVET, Our Reimplementation, Simplified Components, Implementation Deviations, Replicated Experiments (same question but scaled), Independent Experiments, Proposed Extension. Example claim wording: “We independently reimplemented the ED-based compact grouping and exact retrieval pipeline, with a static iSAX-style hierarchy [if actually implemented]. Our experiments use a smaller UCI-derived dataset and an optimized exhaustive baseline, so absolute timings are not directly comparable to the original study.” If no tree, state “We did not reproduce the USI tree or node-level pruning.” If filter absent, state “We did not implement the enhanced scan of Algorithm 2.” Do not claim original results are own.

### 21.2 English video (target 6:45–7:15, 5–8 min course limit)

| Time | Speaker role | English narration cue / screen action |
|---|---|---|
| 0:00–0:45 | A | “Our project studies exact variable-length subsequence retrieval under global scaling and normalization.” Show title, paper citation, example query with different length; outline RQ. |
| 0:45–1:40 | A | “We scale the query using the ceiling-index rule, normalize both sequences, and divide ED by the square root of candidate length.” Show own tiny numeric example and UPAA floor segmentation; explain lower bound, not interpolation. |
| 1:40–2:40 | B | “Adjacent windows share a Block; similar Blocks are sorted by invSAX and grouped into Envelopes.” Show own architecture, raw data pointers, actual implemented tree or flat limitation. |
| 2:40–3:25 | C | “We use a deterministic top-K heap and prune only by a certified lower bound.” Explain seed/refinement and optional Alg2 only if real. Demonstrate `python -m civet.cli validate --config configs/smoke.json` and actual `python -m pytest -q` output (pre-record if slow). |
| 3:25–4:35 | D | Show `python -m civet.cli bench --config configs/smoke.json --out results/pilot`, real-data top-K result and baseline IDs. Explain how formal queries are identical, actual hardware and limits; don't run huge experiment live. |
| 4:35–5:40 | D/B | Show actual F1/F4/F5/F6, measured build/query/prune and memory, explain comparison to paper with caveats. State no speedup if result slower. |
| 5:40–6:30 | D/A | Explain RQ4 autocorrelation design and real F7; “This is an independent empirical study, not a new indexing algorithm.” Discuss hypothesis vs evidence. |
| 6:30–7:00 | C | Limitations, what is omitted, future work and repo/README. Close with correctness and reproducibility. |

Record with OBS/Zoom/Loom or available screen recorder; English narration, readable terminal font, no secrets/private tabs. If live demo unstable, use actual recorded run and clearly say pre-recorded. Upload actual file to Drive/OneDrive/Dropbox or course-permitted storage; verify anyone-with-link or instructor access as required. Add link to report. No video exists at spec stage. Day5 test runtime, audio and accessibility.

## 22. Risk Register and Fallback Plans

Qualitative probability/impact estimates (H/M/L) are planning assumptions, not observed failure probabilities. Owner monitors warning signs and triggers decision by deadline.

| Risk | Probability / impact | Early warning | Mitigation | Fallback | Decision deadline / owner |
|---|---|---|---|---|---|
| paper difficult | M/H | inconsistent interpretation, no hand examples | two-person page review, mapping §5, proof notes | restrict ED and paper-only definitions | D1 noon A |
| UPAA wrong | M/H | floor vs fractional mismatch | test edges/nondivisible, Fraction oracle | repair before any grouping | D2 noon B |
| distance and LB mismatch | M/H | bound exceeds D; missing sqrt l | exact Def6, normalize after scale, interval tests | zero bound/debug, fix before MVR | D2 A |
| USI complexity | H/M | split invariants fail, tree too slow | static prefix grouping, sparse root, leaf overflow | flat invSAX+Envelope MVR honest label; instructor confirmation | D3 end B |
| false dismissal | M/H | topK IDs differ, tie or count mismatch | strict guard, oracle, regression fixture | disable failing pruning layer; if no safe env prune MVR incomplete | D3 A/C |
| candidate explosion | H/H | C exceeds cap | formula preflight, short range | shrink all methods equally | each run D |
| memory high | M/H | RSS 4GiB or available <4GiB | packed arrays, no per-C object, worker watchdog | abort hard threshold, reduce N/batch | D2 pilot/D4 D |
| index build slow | M/H | 5k build>60s | JIT coarse kernel, measure overhead | smaller N, no unproven fast builder | D3 pilot D/B |
| data unavailable | M/H | network/zip errors or license unclear | Day1 UCI fetch, manifest; alternative [R7] | teammate download/approved source; disclose | D1 end D |
| author artifact unavailable | H/M | R2 404, R3 timeout/DNS | raw docs audited, try network on teammate machine | independent paper-only, no author performance comparison | D1 A |
| Windows environment | M/H | no wheel, Numba nextafter unsupported | Python3.11 smoke, lock | all methods Python on reduced dataset, optional WSL | D1 D |
| members unequal progress | M/H | PR late >2h, conflicts | ownership, small tasks, daily gate | transfer explicit task/owner, drop P1 | daily A |
| unfair Python/C++ comparison | M/H | mixed kernel or environment | shared canonical compiled scan, same OS, disclose | rerun like-for-like; no direct paper speedup | D4 C/D |
| extension no effect | M/L | no width/prune trend | predefine H, paired seeds and metrics | publish null/negative result; no post hoc selection | D4 D |
| results contradict paper trend | M/M | index slower, low pruning | analyze stage/candidates/setup difference, retain raw | explain rather than tune until favorable | D4 A/D |
| time insufficient | H/H | D3 not ready, E1 projected >4h | hard freeze, parallel report, staged MVR | MVR, smaller data, drop P1/P2; complete course files | D3/D4 A |
| interval arithmetic too expensive | M/M | build or query cost dominated by nextafter | profile, compile, safe conservative box | reduced N, retain exact certified path; no unproved epsilon | D2/D3 A |
| report/video link inaccessible | M/H | logged-in-only access, filename uncertain | Day5 independent review, instructor verification | alternate allowed platform; retain stable release | D5 D/C |

### 22.1 Minimum / target / stretch exit gates

- MVR: exact distance, independent oracle + optimized exhaustive, UPAA and safe lower bounds, complete Block partition, invSAX grouping, SAX Envelope lower-bound pruning and exact Top-K, real/SYN experimental evidence, RQ4 minimal, report/video/repo. No tree, no node LB, no Algorithm2, no DTW. This retains material representation and compact indexing contributions, not full CIVET.
- Target: MVR + static USI-style tree with prefix routing, node Eq22 and Algorithm1 seed/refinement parity; formal ablation including tree. Still no claim of dynamic/disk/efficient author Block builder/Algorithm2 unless proven.
- Stretch: Target + certified Algorithm2, enhanced scan ablation, additional scale/parameter experiments, maybe P2 isolated after course package. No correctness downgrade for speed. If MVR fails, status incomplete and instructor contact; do not call exhaustive-only successful replication.

## 23. Final Acceptance Checklist

Tick only when actual evidence exists. Minimum quality gates are not performance promises.

### 23.1 Task tracking (all initial unchecked)

- [ ] ENV-001: verified venv, lock, smoke JIT or documented common fallback
- [ ] PAPER-001: source ledger and equations reviewed
- [ ] API-001: frozen config/interfaces
- [ ] DATA-001: validated SeriesStore and enumeration
- [ ] MATH-001: canonical exact distance, numerical edge cases
- [ ] BASELINE-001: independent oracle
- [ ] BASELINE-002: optimized fair exhaustive
- [ ] DATA-002: deterministic synthetic fixtures
- [ ] DATA-003: real data provenance and processing
- [ ] DATA-004: fixed query manifests
- [ ] UPAA-001: integer segmentation and outward features
- [ ] UPAA-002: verified safe pair/set bounds
- [ ] INDEX-001: disjoint Block partition
- [ ] INDEX-002: SAX/invSAX tested
- [ ] INDEX-003: compact Envelope and Eq15
- [ ] SEARCH-001: flat exact TopK and accounting
- [ ] INDEX-004: static USI (target, or explicit MVR downgrade)
- [ ] SEARCH-002: Algorithm1 seed/refinement (target, or explicit MVR downgrade)
- [ ] TEST-001: all active modes pass independent audit
- [ ] EXP-001: benchmark supervisor and schemas
- [ ] EXP-002: real+SYN core metrics and pilot/scale logs
- [ ] EXP-003: ablation and space stats
- [ ] EXT-001: distribution study evidence and limitations
- [ ] EXP-004: figures generated from real data
- [ ] FILTER-001: optional enhanced scan, certified if claimed
- [ ] OPT-001: optional only if completed and separately validated
- [ ] DOC-001: clean-clone README, source repo release
- [ ] DOC-002: English report complete
- [ ] DOC-003: English video 5–8 min and accessible
- [ ] DOC-004: final audit and actual submission verification

### 23.2 Scientific and delivery checks

- [ ] Paper definition and code consistent: ceil scaling, scale-then-z, length normalization, integer floor UPAA, correct η.
- [ ] Exact top-K IDs/order match independent and canonical exhaustive tests; bounds certified and no unsafe prune; ties/edge/constant/empty/multiseries tests recorded.
- [ ] Candidate accounting exact for all successful runs; no false dismissal in test evidence, mathematical proof chain documented; not a blanket floating-point claim beyond validated assumptions.
- [ ] Real dataset source/license/version/hash and query manifests available; no cross-series windows.
- [ ] Benchmark same kernel/OS/threads/config and data/query sets, actual speedup and memory metrics, failures retained, no fabricated performance; p95 sample limitations explained.
- [ ] Report clearly states MVR/target/stretch actual status; original paper metrics attributed, no full paper claim for reduced reproduction; extension not marketed as new algorithm.
- [ ] Clean repository from release tag can install dependencies, `pytest` and smoke run; README command examples verified; no raw confidential data, tokens or improperly redistributed source.
- [ ] English PDF named `XXXX-report.pdf` with actual course identifier and all nine sections; PDF opened/visually checked, references complete, actual group info and contribution statement.
- [ ] GitHub and video actual URLs tested outside owner account, video 5–8 minutes English, report contains both.
- [ ] All course policy/AI-use and actual deadline confirmed; human team submits via required portal and records confirmation. Day5 package complete.

## 24. Future Quantitative Research Extension (Appendix, out of current required scope)

Future project title: *Efficient Financial Time-Series Similarity Search and Market Pattern Research*. Keep current SeriesStore, CandidateID, query API, index and benchmark instrumentation independent of financial data providers. Future steps: (1) obtain licensed point-in-time adjusted close, corporate action metadata, delisting-aware asset universe; index per asset and sampling frequency; (2) log-price pattern retrieval vs returns/volatility as separate experiments, define economic interpretation of z-normalized shape; (3) historical analog retrieval conditioned on market regime using only features available at query time; (4) record forward horizon returns and volatility only after matched window ends, empirical conditional distribution vs matched random/naive baselines; (5) chronological train/validation/test, walk-forward, purging/embargo overlapping windows/labels, no future query/data leakage, no survivorship/look-ahead, transaction costs if later trading evaluated; (6) assess retrieval efficiency/quality and research throughput independently from predictability. Use out-of-sample statistics, uncertainty intervals and multiple-testing control; negative predictive evidence is legitimate. Do not treat resemblance as proof of alpha. Resume bullets only after actual measured results, e.g. “Implemented exact variable-length subsequence retrieval with compact UPAA-based indexing; evaluated correctness and performance on ...” fill actual metrics later, never paper's speedups as personal achievements. No financial strategy/backtest code this week.

## 25. References

Source verification as of 2026-11-25. [R1] math definitions above are derived/explained independently, not verbatim paper text. URLs for external evidence are included here so the Markdown is standalone. Actual downloads and local run evidence must be appended by team.

- **[R1]** Xiong, H., Zhang, H., Wang, Z., He, Z., Wang, P., & Wang, X. S. (2024). CIVET: Exploring Compact Index for Variable-Length Subsequence Matching on Time Series. *Proceedings of the VLDB Endowment*, 17(9), 2123–2135. DOI: https://doi.org/10.14778/3665844.3665845. PDF https://www.vldb.org/pvldb/vol17/p2123-he.pdf ; local uploaded `CIVET.pdf`, read 13 pages. Paper license CC BY-NC-ND 4.0.
- **[R2]** Paper artifact URL: https://github.com/CIVET-TS/CIVET (direct fetch 404; unverified contents).
- **[R3]** Alternative author repository https://github.com/hrxiong/CIVET (search-index result, root timeout and tree restriction; exact commit and source not verified). **[R3a]** https://raw.githubusercontent.com/hrxiong/CIVET/main/README.md ; **[R3b]** https://raw.githubusercontent.com/hrxiong/CIVET/main/LICENSE (GPL v2 text); **[R3c]** https://raw.githubusercontent.com/hrxiong/CIVET/main/test.sh (raw documents retrieved and read). No author build/test executed.
- **[R4]** Hebrail, G. & Berard, A. Individual Household Electric Power Consumption. UCI Machine Learning Repository. DOI https://doi.org/10.24432/C58K54 ; page https://archive.ics.uci.edu/dataset/235/individual%2Bhousehold%2Belectric%2Bpower%2Bconsumption ; download link https://archive.ics.uci.edu/static/public/235/individual%2Bhousehold%2Belectric%2Bpower%2Bconsumption.zip (link verified, fetch size cap, not downloaded); CC BY 4.0.
- **[R5]** UCR Time Series Classification Archive https://www.cs.ucr.edu/~eamonn/time_series_data_2018/ ; Dau et al. (2019), The UCR time series archive, *IEEE/CAA Journal of Automatica Sinica* 6(6), 1293–1305 (paper ref [7]). Dataset listing https://www.timeseriesclassification.com/dataset.php ; **[R5a]** https://www.timeseriesclassification.com/description.php?Dataset=AllGestureWiimoteX ; **[R5b]** https://www.timeseriesclassification.com/description.php?Dataset=GestureMidAirD1 ; **[R5c]** https://www.timeseriesclassification.com/description.php?Dataset=PLAID ; metadata pages and download entries verified; exact author artifact mapping and per-dataset licenses pending.
- **[R6]** PhysioNet CAP Sleep Database v1.0.0 https://physionet.org/content/capslpdb/1.0.0/ ; license https://physionet.org/content/capslpdb/view-license/1.0.0/ (ODC Attribution 1.0). Terzano et al. (2001), Atlas, rules, and recording techniques for the scoring of cyclic alternating pattern (CAP) in human sleep, *Sleep Medicine* 2(6), 537–574 as listed in paper ref [36] (verify against publisher if citing separately). Exact channel/processed author data not verified.
- **[R7]** UCI Appliances Energy Prediction, DOI https://doi.org/10.24432/C5VC8G ; https://archive.ics.uci.edu/dataset/374/appliances-energy-prediction ; CC BY 4.0. Fallback, not original paper dataset; page verified, file not retrieved.
- **[R8]** Original-method references as cited by [R1], not independently read in full here: Keogh et al. (2001), Dimensionality reduction for fast similarity search in large time series databases, *KAIS* (paper [16]); Lin et al. (2003), A symbolic representation of time series, SIGMOD DMKD workshop ([24]); Shieh & Keogh (2008), iSAX: indexing and mining terabyte sized time series, KDD ([34]); Kondylakis et al. (2018), Coconut, PVLDB 12(6) ([20]); Linardi & Palpanas (2018), ULISSE, PVLDB 11(13) ([25]); Rakthanmanon et al. (2012), UCR Suite, KDD ([30]); Rakthanmanon et al. (2013), Addressing Big Data Time Series, ACM TKDD ([31]); Keogh & Ratanamahatana (2005), Exact indexing of dynamic time warping, *KAIS* ([19]). Verify bibliographic metadata and cite independently if implementing beyond CIVET.

### 25.1 Pre-delivery specification consistency review

This is a specification review, not implementation or test execution. Review checks: Def4–8 ↔ distance/upaa API; Eq15/22 ↔ interval boxes and min length factors; Eq25 ↔ optional certified filter; strict ties and processed flags ↔ exactness proof; Block/Envelope memory estimates ↔ no materialized C×l arrays; same kernel ↔ fair baseline; E2/E3/E6/E9 minimum ↔ RQ1–4; Day3 flat-first gate ↔ 5-day delivery; 4-person ownership ↔ task dependencies; report/video checklist ↔ course requirements. Remaining blockers: full author source and commit unavailable in research environment; exact original AGW/GMA axis and GAP/CAP construction not known; dataset byte downloads, Windows environment, implementation tests and performance not yet executed. The team must verify and fill these only from actual evidence, not guess. Numerical contract and static split policy are explicit design decisions, require implementation review and audit, not asserted to be the author's exact code. Team size/skills, actual hours, course deadline/identifier and AI policy require human confirmation. No complete source code was generated by this specification.
