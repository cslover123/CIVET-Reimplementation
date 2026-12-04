# 正式实验放行清单

本文件说明怎样打开 `results/formal`。它本身不是批准。`docs/reproducibility/formal_release_approval.template.json` 也不是批准，不要把它改名为正式记录后直接使用，也不要填入姓名、日期或 `APPROVED`。

## 当前计算

`formal_release_status()` 读取项目里的 `docs/formal_release_approval.json`。此文件可能仅存在于执行实验的本地工作区；公开 checkout 不应依赖原审批记录。本次材料所附历史审批对应 `8a8b162`，并非当前 checkout 的新批准。没有 Git HEAD 时，结果保持 `ready=false`。

CLI 和 `run_experiment` 使用同一套判断。测试夹具里的 `test_fixture=true` 只能打开放在临时仓库里的 formal 目录，不能给本仓库授权。

## 打开前要具备

- 一个已经完成的 Git commit。批准记录写在这次 commit 之外，避免记录和 commit 互相包含。
- 工作区除这份批准记录外没有未提交的代码或配置改动。
- `git status` 本身能够成功。
- 批准记录里的 commit、`src/civet` 源码树 SHA256、`requirements-lock.txt` SHA256，以及每份正式配置的规范 JSON SHA256，都与实际文件一致。
- 复核有两种记录方式，都不能只写状态词 `APPROVED`。`INDEPENDENT_REVIEW` 要求 `human_review` 是组员的复核正文。`SINGLE_OWNER` 用于负责人明确改为单人执行：`independent_human_review` 必须是 `NOT_PERFORMED`，`owner_scope_acceptance` 必须是 `CONFIRMED`，`human_review` 记录负责人的范围确认。这不是独立源码复核。
- 负责人明确接受 `FUNCTIONAL_NO_PRUNING`。
- `api_experiment_freeze` 和 `known_deviations_accepted` 都为 true，表示这次实验接受现有 API 和已知偏差。
- `runtime_certification` 保持 `PENDING`。
- `production_pruning` 保持 `DISABLED_UNCERTIFIED_ENVIRONMENT`。
- `no_paper_pruning_speedup_claim` 为 true。
- 开始时可用 RAM 和结果盘达到配置里的门槛。正式墙钟累计记在 `results/formal/budget_ledger.json`，新的调度接着已消耗的时间计，不从零开始。历史 E2/E3 期间为 E6、EXT-001 最低矩阵和 E10 保留 701 秒。最终累计账本见 [final experiment summary](../final_experiment_summary.md)。开始执行其中某一项时，释放该项对应的预留。CLI 的正式入口走同一个 `run_schedule`。

运行中如果源码或配置文件发生变化，后续 worker 停止。`environment_certified()` 若变成 true，正式入口拒绝，因为当前范围不包含生产剪枝。

## 负责人操作

1. 核对建议的 staging 范围，授权后再本地 commit。不要由代理代为确认复核或范围。
2. 用模板的字段另写 `docs/formal_release_approval.json`，填入刚才那个 commit 和当时的哈希。
3. 不要把这份批准文件再提交进同一个被证明的 commit。正式结果目录会保存它的副本和 SHA256。
4. 再次运行 `formal_release_status()`。仅当 `ready=true` 且负责人授权新实验范围时，才运行对应配置。原正式矩阵已经完成；不要为了文档更新重跑。
