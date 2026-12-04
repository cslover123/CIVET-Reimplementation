# AGENTS.md

> Historical development record (November 2026). Status, plans, and paths are preserved as recorded; not current release instructions. See the [Final Report](../../report/submission/CIVET_report_final.pdf) and [current documentation index](../README.md).

本文件是给编码代理的短规则。数学定义、接口、任务和实验协议以仓库根目录的 `CIVET_PROJECT_SPEC.md` 为唯一规范。两者冲突时以规范为准，并先记入 `docs/decisions.md`，不得静默改代码。

优先级：Correctness First, Reproducibility Second, Performance Third, Novelty Fourth.

## 开工前

1. 先读规范中的对应任务卡（§12）、相关论文章节（`references/CIVET.pdf`）、`docs/decisions.md` 和 `docs/progress.md`。PDF 缺失时不要编造公式。
2. 一次只做一个 Task ID，并先说明目标、论文依据、接口、前后条件、测试和将修改的文件。不生成整个仓库，不提前实现未到依赖的索引或检索。
3. 正式运行前设置单线程：`OMP_NUM_THREADS`、`MKL_NUM_THREADS`、`OPENBLAS_NUM_THREADS`、`NUMBA_NUM_THREADS` 均为 `1`。Numba 使用 `fastmath=False`。

## 禁止事项

- 不改缩放方向与顺序、归一化、长度因子、候选定义、UPAA 分段、下界、tie 规则或公共接口。上述变更必须先得到人工批准并写入 ADR。
- 不把普通 PAA 当作 UPAA，不把近似检索标成 exact，不用未证明的剪枝，不在实现里写死期望输出。
- 不复制或逐行翻译作者 GPL 源码。外部代码和库记入 `docs/sources.md`。
- 不分配按候选展开的窗口矩阵，不为每个候选创建 Python 对象。
- 不删除失败测试、不放宽容差来掩盖错误、不伪造结果或性能数字。
- 不执行作者脚本中的删除命令，不在未经同意时提交、推送或删除文件。

## 结束一项任务时

实际运行对应测试，报告命令、退出码、结果、环境和未解决问题，并更新 `docs/progress.md` 与 `docs/decisions.md`。可以建议提交信息和下一项任务，但不要自行提交。
