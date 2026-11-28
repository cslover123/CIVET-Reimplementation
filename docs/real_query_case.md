# E10 真实检索案例

日期：2026-11-29。查询按 manifest 顺序取 `gap_core` 的第一条，query_id=1。没有按检索效果挑选。K=5，长度范围 [32,64]，方法是 exhaustive 和 usi，重复 2 次。

Run：`20261128T181703Z_c7708769_0f746cc3`。4 行查询、4 个 worker、20 行匹配。两次重复和两种方法的完整 Top-5 Match.key 相同。`exact_evaluated=163449`，剪枝计数为 0，`aggregate_usable=true`。

查询来源窗口是 series 1、起点 277、长度 46，记录时间从 `2006-12-16 17:24:00` 起按 60 秒间隔推算。该前缀的 manifest 记录 `timestamp_gap_events=0`。Top-5 没有一条与这个来源窗口的 series、start、length 完全相同。Rank 1 的起点是 278、长度 46，比来源窗口后移一个采样点。

| Rank | Series | Start | Length | Distance | Start time |
|---:|---:|---:|---:|---:|---|
| 1 | 1 | 278 | 46 | 0.277081 | 2006-12-16 22:02:00 |
| 2 | 1 | 273 | 46 | 0.726881 | 2006-12-16 21:57:00 |
| 3 | 1 | 1080 | 40 | 0.738883 | 2006-12-17 11:24:00 |
| 4 | 1 | 4499 | 33 | 0.740031 | 2006-12-19 20:23:00 |
| 5 | 1 | 1334 | 40 | 0.740915 | 2006-12-17 15:38:00 |

图 `figures/f8_real_query.png` 把查询按 Definition 4 缩放到每个候选的长度，再与候选一起做总体 z-normalization。原始值和标准化值在 `figures/e10_case.json`。坐标摘要在 `figures/e10_matches.csv`。
