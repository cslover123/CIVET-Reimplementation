# P0 Core Freeze Candidate

> Historical development record (November 2026). Status, plans, and paths are preserved as recorded; not current release instructions. See the [Final Report](../../report/submission/CIVET_report_final.pdf) and [current documentation index](../README.md).

日期：2026-11-28。这不是 freeze tag，也没有人工签字。

```text
Core Functional Target = USI_STATIC_ED
Core Functional Correctness = PASSED_ON_TESTED_INPUTS
Certified Pruning = DISABLED
Core Freeze Candidate = FUNCTIONAL_NO_PRUNING
TEST-001 Functional Audit = PASSED_PENDING_HUMAN_REVIEW
TEST-001 Full Acceptance = PENDING_RUNTIME_CERTIFICATION_AND_HUMAN_REVIEW
Human Review = PENDING
API Freeze = NOT_FROZEN
```

静态 USI 保留。它没有因为运行环境尚未认证而被删除。已测输入上，exhaustive、pair、block、envelope 和四种 `max_visit` 的完整键与 canonical full-sort 一致。USI 分区和 Algorithm 1 的 ED 适配没有发现新的正确性 blocker。

这不表示安全剪枝已经验收。正式剪枝率实验必须另定范围。数据准备和以后的 benchmark harness 可以继续，但不能把未认证剪枝写成加速结果。

Algorithm 2 仍是 `NOT_IMPLEMENTED`。没有伪造 freeze tag，也没有把此前任务标成 DONE。

Git Commit: Not available — no initial commit yet.
