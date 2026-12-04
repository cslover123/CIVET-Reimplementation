# Technical documentation

Start with the [Final Report](../report/submission/CIVET_report_final.pdf) and [repository README](../README.md). The report describes the final course evaluation; these documents provide implementation details, evidence and dated development records.

| Topic | Documents |
|---|---|
| Final results | [Final experiment summary](final_experiment_summary.md), [experiment notes](experiments/README.md) |
| Contributions and sources | [Team contributions and dated work log](contributions.md), [sources](sources.md) |
| Design | [Design contracts](design/README.md), [architecture](design/architecture.svg), [mathematical notes](design/math.md) |
| Validation | [Correctness, numerical, runtime and resource audits](validation/README.md) |
| Reproducibility | [Evidence, checkpoint, and gate](reproducibility/README.md), [report evidence map](reproducibility/report_evidence.md) |
| Historical records | [Development archive](development/README.md), [superseded drafts](drafts/README.md) |

The formal scope is `FUNCTIONAL_NO_PRUNING`; production certification remains incomplete. Historical contract/status descriptions are not current release claims. The gate reads `docs/formal_release_approval.json`; a local historical approval is not portable and should not be committed as a new approval. The template is [here](reproducibility/formal_release_approval.template.json).

The final slides and report source are in [report/submission](../report/submission/). Some historical logs and code comments retain the paths used when written. See the directory indices for current locations.
