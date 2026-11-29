# Technical documentation

`docs/` is grouped by purpose. Historical logs keep the paths they used when they were written. This index gives the current locations.

The local approval file `docs/formal_release_approval.json` stays here and is not tracked. The gate reads that exact path. The template is `docs/reproducibility/formal_release_approval.template.json` and is not an approval.

`docs/drafts/` is a historical draft directory. It is not the final course report, slides, or video.

Comments in `src/civet/distance.py`, `src/civet/baseline.py`, `src/civet/bounds.py`, and `src/civet/data.py` still name the old document paths. Those comments were not edited.

## At this level

- `docs/final_experiment_summary.md`: measured formal summary. SYN 20k is the E4 series. The 50k prefixes remain part of the published manifests.
- `docs/contributions.md`: actual work and AI-assistance record. Independent human review was not performed.
- `docs/sources.md`: software and data source notes.

## Design

Mathematical notes, the architecture drawing, index and search contracts, and data contracts are in `docs/design/`. The archived specification is `docs/development/CIVET_PROJECT_SPEC.md`. The benchmark harness contract is `docs/design/benchmark_contract.md`.

## Experiments

E2 and E3 are in `docs/experiments/core_benchmark_results.md`. E4 is `docs/experiments/scalability_results.md`. E5 is `docs/experiments/length_range_results.md`. E6 is `docs/experiments/ablation_results.md`. E9 is `docs/experiments/distribution_study_results.md`. E10 is `docs/experiments/real_query_case.md`. Figures are in `figures/`.

## Validation

- `docs/validation/correctness_audit.md`
- `docs/validation/numerical_audit.md`
- `docs/validation/runtime_certification.md`
- `docs/validation/resource_monitoring.md`

## Reproducibility

- `README.md`: install, smoke, and the evidence-zip command.
- `CIVET_experiment_evidence.zip`: redacted formal results, including six E9 bind failures.
- `docs/reproducibility/release_checkpoint.md`
- `docs/reproducibility/formal_release_checklist.md`
- `docs/reproducibility/formal_release_approval.template.json`
- `docs/reproducibility/report_evidence.md`

## Historical records

- `docs/development/`: specification, progress, decisions, experiment plan, former agent instructions, and `core_freeze_candidate.md`.
- `docs/drafts/`: report, video script, recording steps, and submission checklist.
