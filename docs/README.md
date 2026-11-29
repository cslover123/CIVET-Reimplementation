# Technical documentation

This index is the current map of `docs/`. Historical notes keep the paths they used at the time. Those paths are not rewritten.

`docs/drafts/` is a historical draft directory. It is not the final course report, slide deck, or video.

`src/civet/distance.py` and `src/civet/baseline.py` still name `CIVET_PROJECT_SPEC.md` and `docs/decisions.md` in comments. Those comments were left unchanged. The current files are `docs/development/CIVET_PROJECT_SPEC.md` and `docs/development/decisions.md`.

## Mathematical foundations

- `docs/development/CIVET_PROJECT_SPEC.md`: archived project specification.
- `docs/math.md`: paper reading notes and worked checks. It follows the specification.

## Indexing and search

- `docs/block_contract.md`
- `docs/envelope_contract.md`
- `docs/sax_contract.md`
- `docs/search_contract.md`
- `docs/usi_contract.md`
- `docs/usi_search_contract.md`
- `docs/architecture.svg`

## Datasets

- `docs/data_manifest.md`
- `docs/synthetic_data.md`
- `docs/real_data.md`
- `docs/workload_contract.md`
- `data/processed/gap_uci/ATTRIBUTION.md`

SYN 20k is the series used by E4. The 50k prefixes are part of the published manifests and workload compatibility tables.

## Correctness and numerical safety

- `docs/correctness_audit.md`
- `docs/numerical_audit.md`
- `docs/runtime_certification.md`
- `docs/core_freeze_candidate.md`
- `docs/benchmark_contract.md`
- `docs/resource_monitoring.md`

## Experimental results

- `docs/final_experiment_summary.md`
- `docs/core_benchmark_results.md`
- `docs/ablation_results.md`
- `docs/distribution_study_results.md`
- `docs/scalability_results.md`
- `docs/length_range_results.md`
- `docs/real_query_case.md`
- `docs/report_evidence.md`: maps the historical report draft to local files.
- `figures/`: F1–F8, provenance, and summary tables.

## Reproducibility

- `README.md`: install, smoke, and the evidence-zip command.
- `CIVET_experiment_evidence.zip`: redacted formal results, including six E9 bind failures.
- `docs/release_checkpoint.md`: test, smoke, and commit roles.
- `docs/formal_release_checklist.md`
- `docs/formal_release_approval.template.json`: template only. The local approval file stays untracked.
- `docs/sources.md`
- `docs/contributions.md`: actual work and AI-assistance record. Independent human review was not performed.

## Historical records

- `docs/development/AGENTS.md`
- `docs/development/CIVET_PROJECT_SPEC.md`
- `docs/development/progress.md`
- `docs/development/decisions.md`
- `docs/development/experiment_plan.md`
- `docs/drafts/report.md`
- `docs/drafts/video_script.md`
- `docs/drafts/video_demo_steps.md`
- `docs/drafts/submission_checklist.md`
