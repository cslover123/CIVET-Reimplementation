"""Build F1–F8 from formal CSV files.

Statistics use the repeat median first. Query-level medians are then summarized
across distinct queries. E9 sample rows stay inside each seed.
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import math
from datetime import datetime, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from civet.bench import _config_sha256
from civet.data import load_store
from civet.distance import normalize, scale_uniform

ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / "results" / "formal"
FIGURES = ROOT / "figures"
STATS_PATH = ROOT / "scripts" / "formal_stats.py"
SPEC = importlib.util.spec_from_file_location("formal_stats", STATS_PATH)
stats = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(stats)

COLORS = {
    "exhaustive": "#4C4C4C",
    "pair": "#1F77B4",
    "block": "#2CA02C",
    "envelope": "#FF7F0E",
    "usi": "#9467BD",
}
PRUNE = ("pruned_pair", "pruned_block", "pruned_env", "pruned_node", "pruned_start")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def config_names() -> dict[str, str]:
    found = {}
    for path in sorted((ROOT / "configs").glob("*.json")):
        try:
            found[_config_sha256(path)] = path.name
        except (OSError, ValueError, json.JSONDecodeError):
            continue
    return found


def load_runs() -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    names = config_names()
    runs = []
    failures = []
    for directory in sorted(path for path in FORMAL.iterdir() if path.is_dir()):
        status = directory / "status.jsonl"
        if not (directory / "queries.csv").exists():
            if not status.exists():
                continue
            failures.append({"run_id": directory.name, "reason": status.read_text(encoding="utf-8").splitlines()[0]})
            continue
        environment = json.loads((directory / "environment.json").read_text(encoding="utf-8"))
        aggregate = json.loads((directory / "aggregate_status.json").read_text(encoding="utf-8"))
        digest = str(environment["config_sha256"])
        runs.append(
            {
                "run_id": directory.name,
                "directory": directory,
                "config_sha256": digest,
                "config_name": names.get(digest, "unmatched"),
                "git_commit": environment["git_commit"],
                "source_tree_sha256": environment["source_tree_sha256"],
                "aggregate_usable": aggregate.get("aggregate_usable"),
                "queries": read_csv(directory / "queries.csv"),
                "builds": read_csv(directory / "builds.csv"),
                "matches": read_csv(directory / "matches.csv"),
            }
        )
    return runs, failures


def select(runs: list[dict[str, object]], config_name: str) -> dict[str, object]:
    found = [run for run in runs if run["config_name"] == config_name]
    if len(found) != 1:
        raise RuntimeError(f"{config_name} matched {len(found)} successful runs")
    return found[0]


def query_summary(run: dict[str, object], method: str) -> dict[str, float | int] | None:
    return stats.summarize(stats.per_query_median(run["queries"], method, "query_ms"))


def apply_style() -> None:
    plt.rcParams.update(
        {
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "savefig.facecolor": "white",
            "font.size": 11,
            "axes.titlesize": 12,
            "axes.labelsize": 11,
            "legend.fontsize": 9,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
        }
    )


def save(figure: plt.Figure, stem: str) -> list[str]:
    FIGURES.mkdir(parents=True, exist_ok=True)
    paths = []
    for suffix in ("png", "pdf"):
        target = FIGURES / f"{stem}.{suffix}"
        figure.savefig(target, dpi=300 if suffix == "png" else None, bbox_inches="tight", pad_inches=0.22)
        paths.append(str(target.relative_to(ROOT)).replace("\\", "/"))
    plt.close(figure)
    return paths


def grouped_bars(axis, labels: list[str], methods: list[str], summaries: dict[tuple[str, str], dict]) -> None:
    width = 0.8 / len(methods)
    positions = np.arange(len(labels))
    for index, method in enumerate(methods):
        medians, lower, upper = [], [], []
        for label in labels:
            item = summaries[(label, method)]
            medians.append(item["median"])
            lower.append(item["median"] - item["min"])
            upper.append(item["max"] - item["median"])
        axis.bar(
            positions + (index - (len(methods) - 1) / 2) * width,
            medians,
            width=width,
            color=COLORS[method],
            label=method,
            yerr=np.vstack([lower, upper]),
            capsize=3,
            error_kw={"elinewidth": 0.8},
        )
    axis.set_xticks(positions, labels)
    axis.set_ylabel("Query time (ms)")
    axis.legend(frameon=False)


def file_record(path: Path) -> dict[str, str]:
    return {"path": str(path.relative_to(ROOT)).replace("\\", "/"), "sha256": sha256(path)}


def run_files(run: dict[str, object]) -> list[dict[str, str]]:
    directory = run["directory"]
    return [file_record(directory / name) for name in ("queries.csv", "builds.csv", "matches.csv", "environment.json")]


def make_f1(runs: list[dict[str, object]]) -> dict[str, object]:
    panels = {
        "SYN": (select(runs, "e2_syn_5k.json"), select(runs, "e3_syn_5k.json")),
        "GAP": (select(runs, "e2_gap_5k.json"), select(runs, "e3_gap_5k.json")),
    }
    figure, axes = plt.subplots(1, 2, figsize=(10.8, 4.8))
    e2_methods = ["exhaustive", "envelope", "usi"]
    e2 = {}
    for label, (core, _) in panels.items():
        for method in e2_methods:
            e2[(label, method)] = query_summary(core, method)
    grouped_bars(axes[0], list(panels), e2_methods, e2)
    axes[0].set_title("E2, K=1")
    e3 = {}
    for label, (_, core) in panels.items():
        for method in ("exhaustive", "usi"):
            e3[(label, method)] = query_summary(core, method)
    grouped_bars(axes[1], list(panels), ["exhaustive", "usi"], e3)
    axes[1].set_title("E3, K=10")
    figure.suptitle("Core query time: median of repeats, then median across 20 queries")
    figure.tight_layout()
    paths = save(figure, "f1_core_latency")
    inputs = []
    for pair in panels.values():
        inputs.extend(run_files(pair[0]))
        inputs.extend(run_files(pair[1]))
    return {"figure": "F1", "paths": paths, "inputs": inputs, "statistic": "Per query, median of 3 repeats; bar is the median of 20 queries; whiskers are the minimum and maximum of those query medians. Exploratory nearest-rank p95 is stored in the summary CSV because n=20."}


def make_f2(runs: list[dict[str, object]]) -> dict[str, object]:
    chosen = [
        ("1,000", select(runs, "e4_syn_1k.json")),
        ("5,000", select(runs, "e4_syn_5k.json")),
        ("20,000", select(runs, "e4_syn_20k.json")),
    ]
    figure, axes = plt.subplots(1, 2, figsize=(10.8, 4.8))
    x = np.arange(len(chosen))
    for method in ("exhaustive", "usi"):
        medians, lower, upper = [], [], []
        for _, run in chosen:
            item = query_summary(run, method)
            medians.append(item["median"])
            lower.append(item["median"] - item["min"])
            upper.append(item["max"] - item["median"])
        axes[0].errorbar(x, medians, yerr=np.vstack([lower, upper]), marker="o", color=COLORS[method], label=method, capsize=3)
    axes[0].set_xticks(x, [label for label, _run in chosen])
    axes[0].set_xlabel("Series length N")
    axes[0].set_ylabel("Query time (ms)")
    axes[0].set_title("Query time")
    axes[0].legend(frameon=False)
    builds = []
    for _, run in chosen:
        values = [float(row["build_ms"]) for row in run["builds"] if row["method"] == "usi"]
        builds.append(values)
    axes[1].bar(x, [float(np.median(values)) for values in builds], color=COLORS["usi"], label="usi")
    for index, values in enumerate(builds):
        axes[1].plot([index, index], [min(values), max(values)], color="black", linewidth=1)
    axes[1].set_xticks(x, [label for label, _run in chosen])
    axes[1].set_xlabel("Series length N")
    axes[1].set_ylabel("Build time (ms)")
    axes[1].set_title("USI build time")
    figure.suptitle("E4 scalability on one shared SYN workload")
    figure.tight_layout()
    paths = save(figure, "f2_scalability")
    inputs = []
    for _, run in chosen:
        inputs.extend(run_files(run))
    return {"figure": "F2", "paths": paths, "inputs": inputs, "statistic": "Query whiskers are the min and max of 10 per-query medians of 2 repeats. Build points show both repeats."}


def make_f3(runs: list[dict[str, object]]) -> dict[str, object]:
    chosen = [
        ("[32, 48]\nC=84,337", select(runs, "e5_gap_32_48.json")),
        ("[32, 64]\nC=163,449", select(runs, "e5_gap_32_64.json")),
    ]
    figure, axis = plt.subplots(figsize=(7.2, 4.4))
    summaries = {}
    labels = [label for label, _run in chosen]
    for label, run in chosen:
        for method in ("exhaustive", "usi"):
            summaries[(label, method)] = query_summary(run, method)
    grouped_bars(axis, labels, ["exhaustive", "usi"], summaries)
    axis.set_xlabel("Candidate length range")
    axis.set_title("E5 query time on the same 10 GAP queries")
    figure.tight_layout()
    paths = save(figure, "f3_length_range")
    inputs = []
    for _, run in chosen:
        inputs.extend(run_files(run))
    return {"figure": "F3", "paths": paths, "inputs": inputs, "statistic": "Median of 2 repeats, then median and min/max across 10 queries. Each length range has its own index and reference."}


def make_f4(runs: list[dict[str, object]]) -> dict[str, object]:
    e6 = [("SYN", select(runs, "e6_syn_5k.json")), ("GAP", select(runs, "e6_gap_5k.json"))]
    methods = ["pair", "block", "envelope", "usi"]
    figure, axes = plt.subplots(1, 2, figsize=(10.8, 4.8))
    width = 0.18
    positions = np.arange(len(e6))
    for index, method in enumerate(methods):
        bytes_ = []
        times = []
        for _, run in e6:
            rows = [row for row in run["builds"] if row["method"] == method]
            bytes_.append(float(rows[0]["index_bytes"]))
            times.append(float(np.median([float(row["build_ms"]) for row in rows])))
        axes[0].bar(positions + (index - 1.5) * width, bytes_, width=width, color=COLORS[method], label=method)
        axes[1].bar(positions + (index - 1.5) * width, times, width=width, color=COLORS[method], label=method)
    for axis, ylabel, title in (
        (axes[0], "Logical index bytes", "Index payload"),
        (axes[1], "Build time (ms)", "Median build time"),
    ):
        axis.set_xticks(positions, [label for label, _run in e6])
        axis.set_ylabel(ylabel)
        axis.set_title(title)
        axis.legend(frameon=False)
    figure.suptitle("E6 index cost with production pruning off")
    figure.tight_layout()
    paths = save(figure, "f4_index_cost")
    inputs = []
    for _, run in e6:
        inputs.extend(run_files(run))
    return {"figure": "F4", "paths": paths, "inputs": inputs, "statistic": "Bytes are the harness index_bytes field. Exhaustive has an empty index cell and is omitted. Build time is the median of the recorded repeats."}


def make_f5(runs: list[dict[str, object]]) -> dict[str, object]:
    chosen = [("SYN", select(runs, "e6_syn_5k.json")), ("GAP", select(runs, "e6_gap_5k.json"))]
    methods = ["exhaustive", "pair", "block", "envelope", "usi"]
    summaries = {}
    labels = [label for label, _run in chosen]
    for label, run in chosen:
        for method in methods:
            summaries[(label, method)] = query_summary(run, method)
    figure, axis = plt.subplots(figsize=(8.6, 4.8))
    grouped_bars(axis, labels, methods, summaries)
    axis.set_title("E6 ablation: structure cost, pruning counts are zero")
    figure.tight_layout()
    paths = save(figure, "f5_ablation")
    inputs = []
    for _, run in chosen:
        inputs.extend(run_files(run))
    return {"figure": "F5", "paths": paths, "inputs": inputs, "statistic": "Median of 2 repeats, then median and min/max across 10 queries. A shorter bar is lower latency, not evidence of pruning."}


def make_f6(runs: list[dict[str, object]]) -> dict[str, object]:
    labels = []
    evaluated = []
    pruned = []
    inputs = []
    order = [
        "e2_syn_5k.json", "e2_gap_5k.json", "e3_syn_5k.json", "e3_gap_5k.json",
        "e4_syn_1k.json", "e4_syn_5k.json", "e4_syn_20k.json",
        "e5_gap_32_48.json", "e5_gap_32_64.json",
        "e6_syn_5k.json", "e6_gap_5k.json",
        "e9_s101_r0p00.json", "e9_s101_r0p95.json", "e9_s102_r0p00.json", "e9_s102_r0p95.json", "e9_s103_r0p00.json", "e9_s103_r0p95.json",
        "e10_gap_k5.json",
    ]
    for name in order:
        run = select(runs, name)
        ratios = []
        prune_values = []
        for row in run["queries"]:
            if row["status"] != "ok":
                continue
            total = float(row["total_candidates"])
            ratios.append(float(row["exact_evaluated"]) / total)
            prune_values.append(sum(float(row[field]) for field in PRUNE) / total)
        labels.append(name.removesuffix(".json").replace("_", "\n"))
        evaluated.append(float(np.median(ratios)))
        pruned.append(float(np.median(prune_values)))
        inputs.extend(run_files(run))
    figure, axis = plt.subplots(figsize=(13.2, 5.4))
    x = np.arange(len(labels))
    axis.bar(x - 0.18, evaluated, width=0.36, color="#4C4C4C", label="exact_evaluated / C")
    axis.bar(x + 0.18, pruned, width=0.36, color="#C44E52", label="five prune counts / C")
    axis.scatter(x + 0.18, pruned, color="#C44E52", s=16, zorder=3)
    axis.set_xticks(x, labels, fontsize=8)
    axis.tick_params(axis="x", pad=2)
    axis.set_ylim(0, 1.15)
    axis.set_ylabel("Fraction of candidates")
    axis.set_title("Formal runs evaluated every candidate; production pruning stayed at zero")
    axis.legend(frameon=False)
    figure.tight_layout()
    paths = save(figure, "f6_correctness")
    return {"figure": "F6", "paths": paths, "inputs": inputs, "statistic": "Each bar is the median across successful query rows in that run. The red series is the sum of the five prune counters divided by C."}


def make_f7() -> dict[str, object]:
    widths = read_csv(FORMAL / "extension" / "widths.csv")
    tight = read_csv(FORMAL / "extension" / "tightness.csv")
    by_seed = {}
    for row in widths:
        by_seed.setdefault(row["seed"], {})[row["rho"]] = row
    metrics = {
        "Block width": "block_width_mean",
        "Envelope width": "envelope_width_mean",
        "NN distance": "nearest_distance_median",
    }
    figure, axes = plt.subplots(2, 3, figsize=(11.4, 7.6))
    seeds = sorted(by_seed)
    for axis, (title, field) in zip(axes[0], metrics.items()):
        for seed in seeds:
            ys = [float(by_seed[seed][rho][field]) for rho in ("0.0", "0.95")]
            axis.plot([0, 0.95], ys, marker="o", label=f"seed {seed}")
        axis.set_title(title)
        axis.set_xlabel("rho")
        axis.set_xticks([0, 0.95], ["0", "0.95"])
    axis = axes[0][0]
    axis.legend(frameon=False, fontsize=8)
    for axis, rho in zip(axes[1], ("0.0", "0.95")):
        values = [math.sqrt(float(row["envelope_lb2"])) for row in tight if row["rho"] == rho and row["envelope_status"] == "ok"]
        distances = [float(row["distance"]) for row in tight if row["rho"] == rho and row["envelope_status"] == "ok"]
        axis.boxplot([values, distances], tick_labels=["sqrt(LB2)", "D"], showfliers=False)
        axis.set_title(f"Within-seed samples, rho={rho}")
        axis.set_ylabel("Distance unit")
    zero = []
    for seed in seeds:
        fractions = []
        for rho in ("0.0", "0.95"):
            chosen = [float(row["envelope_lb2"]) for row in tight if row["seed"] == seed and row["rho"] == rho]
            fractions.append(sum(value == 0.0 for value in chosen) / len(chosen))
        zero.append(fractions)
    for seed, fractions in zip(seeds, zero):
        axes[1][2].plot([0, 0.95], fractions, marker="o", label=f"seed {seed}")
    axes[1][2].set_title("Fraction with LB2 = 0")
    axes[1][2].set_xlabel("rho")
    axes[1][2].set_xticks([0, 0.95], ["0", "0.95"])
    axes[1][2].set_ylim(0, 1)
    axes[1][2].legend(frameon=False, fontsize=8)
    figure.suptitle("E9 paired seeds; boxes pool samples and are not independent datasets")
    figure.tight_layout()
    paths = save(figure, "f7_distribution")
    return {
        "figure": "F7",
        "paths": paths,
        "inputs": [file_record(FORMAL / "extension" / "widths.csv"), file_record(FORMAL / "extension" / "tightness.csv")],
        "statistic": "Lines connect the same seed at rho=0 and rho=0.95. Boxplots describe the 1,000 candidate samples inside each rho and are not additional paired replicates.",
    }


def make_f8(runs: list[dict[str, object]]) -> dict[str, object]:
    run = select(runs, "e10_gap_k5.json")
    matches = [row for row in run["matches"] if row["method"] == "exhaustive" and row["repeat"] == "0"]
    matches.sort(key=lambda row: int(row["rank"]))
    other = [row for row in run["matches"] if row["method"] == "usi" and row["repeat"] == "0"]
    if [(row["distance_hex"], row["series_id"], row["start"], row["length"]) for row in matches] != [
        (row["distance_hex"], row["series_id"], row["start"], row["length"]) for row in sorted(other, key=lambda row: int(row["rank"]))
    ]:
        raise RuntimeError("E10 exhaustive and USI Top-5 differ")
    workload = json.loads((ROOT / "data/queries/gap_core/workload.json").read_text(encoding="utf-8"))
    query_record = workload["queries"][0]
    query = np.load(ROOT / query_record["query_path"], allow_pickle=False)
    store = load_store(ROOT / "data/manifests/gap_uci-9f84b46ade8a-ee70a0a047a0.json")
    series = store[0].values
    manifest = json.loads((ROOT / "data/manifests/gap_uci-9f84b46ade8a-ee70a0a047a0.json").read_text(encoding="utf-8"))
    origin = datetime.strptime(str(manifest["series"][0]["start_time"]), "%d/%m/%Y %H:%M:%S")
    figure, axes = plt.subplots(5, 1, figsize=(8.2, 14.5), sharey=True)
    case_rows = []
    for axis, row in zip(axes, matches):
        length = int(row["length"])
        start = int(row["start"])
        candidate = np.ascontiguousarray(series[start : start + length], dtype=np.float64)
        scaled = normalize(scale_uniform(np.ascontiguousarray(query, dtype=np.float64), length))
        normalized = normalize(candidate)
        xs = np.arange(length)
        axis.plot(xs, scaled, color="#4C4C4C", label="scaled query")
        axis.plot(xs, normalized, color="#9467BD", label="matched candidate")
        distance = float.fromhex(row["distance_hex"])
        stamp = origin + timedelta(minutes=start)
        axis.set_title(f"Rank {row['rank']}, length {length}, distance {distance:.6f}")
        axis.set_xlabel("Sample index within the candidate")
        axis.set_ylabel("z-normalized value")
        if int(row["rank"]) == 1:
            axis.legend(frameon=False)
        relation = stats.source_window_relation(
            int(row["series_id"]),
            start,
            length,
            int(query_record["source_series_id"]),
            int(query_record["source_start"]),
            int(query_record["source_length"]),
        )
        case_rows.append(
            {
                "rank": int(row["rank"]),
                "series_id": int(row["series_id"]),
                "start": start,
                "length": length,
                "distance": distance,
                "start_time": stamp.strftime("%Y-%m-%d %H:%M:%S"),
                "exact_source_match": relation["exact_source_match"],
                "source_overlap": relation["source_overlap"],
                "source_overlap_points": relation["source_overlap_points"],
                "query_raw": json.dumps(query.tolist()),
                "candidate_raw": json.dumps(candidate.tolist()),
                "query_z": json.dumps(scaled.tolist()),
                "candidate_z": json.dumps(normalized.tolist()),
            }
        )
    figure.suptitle("E10 actual Top-5 shapes, GAP query 1")
    figure.tight_layout()
    paths = save(figure, "f8_real_query")
    write_csv(FIGURES / "e10_matches.csv", [{key: value for key, value in row.items() if key not in {"query_raw", "candidate_raw", "query_z", "candidate_z"}} for row in case_rows])
    (FIGURES / "e10_case.json").write_text(json.dumps(case_rows, indent=2) + "\n", encoding="utf-8")
    return {
        "figure": "F8",
        "paths": paths,
        "inputs": run_files(run) + [file_record(ROOT / "data/queries/gap_core/query_000001.npy"), file_record(ROOT / manifest["series"][0]["path"])],
        "statistic": "Repeat 0 exhaustive Top-5. The query is scaled to each candidate length by Definition 4 and both series are population z-normalized. Timestamp is the series start plus start index minutes because the stored prefix has a 60-second grid and no recorded gap. source_overlap counts the positive-length intersection of half-open windows on the same series. exact_source_match also requires the same start and length.",
    }


def summary_rows(runs: list[dict[str, object]]) -> list[dict[str, object]]:
    rows = []
    for run in runs:
        methods = sorted({row["method"] for row in run["queries"]})
        base = stats.per_query_median(run["queries"], "exhaustive", "query_ms") if "exhaustive" in methods else {}
        for method in methods:
            medians = stats.per_query_median(run["queries"], method, "query_ms")
            item = stats.summarize(medians)
            if item is None:
                continue
            paired = stats.summarize(stats.paired_ratios(base, medians)) if base and method != "exhaustive" else None
            builds = [row for row in run["builds"] if row["method"] == method]
            rows.append(
                {
                    "config": run["config_name"],
                    "run_id": run["run_id"],
                    "git_commit": run["git_commit"],
                    "source_tree_sha256": run["source_tree_sha256"],
                    "method": method,
                    "queries": item["n"],
                    "query_ms_median": item["median"],
                    "query_ms_min": item["min"],
                    "query_ms_max": item["max"],
                    "query_ms_p95_exploratory": "" if stats.exploratory_p95(medians) is None else stats.exploratory_p95(medians),
                    "overall_median_ratio": "" if method == "exhaustive" else stats.overall_median_ratio(base, medians),
                    "paired_ratio_median": "" if paired is None else paired["median"],
                    "paired_ratio_min": "" if paired is None else paired["min"],
                    "paired_ratio_max": "" if paired is None else paired["max"],
                    "build_ms_median": float(np.median([float(row["build_ms"]) for row in builds])),
                    "index_bytes": builds[0]["index_bytes"],
                    "rss_worker_peak_max": max(int(row["rss_worker_peak"]) for row in builds),
                    "candidates": run["queries"][0]["total_candidates"],
                    "aggregate_usable": run["aggregate_usable"],
                }
            )
    return rows


def main() -> None:
    apply_style()
    runs, failures = load_runs()
    provenance = [make_f1(runs), make_f2(runs), make_f3(runs), make_f4(runs), make_f5(runs), make_f6(runs), make_f7(), make_f8(runs)]
    rows = summary_rows(runs)
    write_csv(FIGURES / "summary_stats.csv", rows)
    inventory = []
    for run in runs:
        for item in run_files(run):
            inventory.append({"run_id": run["run_id"], "config": run["config_name"], "git_commit": run["git_commit"], **item, "status": "ok"})
    for failure in failures:
        inventory.append({"run_id": failure["run_id"], "config": "", "git_commit": "", "path": f"results/formal/{failure['run_id']}/status.jsonl", "sha256": sha256(FORMAL / failure["run_id"] / "status.jsonl"), "status": failure["reason"]})
    write_csv(FIGURES / "run_inventory.csv", inventory)
    (FIGURES / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"runs": len(runs), "failures": len(failures), "summary_rows": len(rows)}, indent=2))


if __name__ == "__main__":
    main()
