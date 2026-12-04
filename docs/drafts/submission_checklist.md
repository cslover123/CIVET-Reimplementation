# Submission checklist

> Superseded historical draft. Do not use its placeholders, recording status or submission instructions as current facts. The [Final Report](../../report/submission/CIVET_report_final.pdf) and [final slides](../../report/submission/CIVET_presentation.pptx) supersede it.

This is a draft checklist for the owner. It is not a claim that the course package has been submitted.

## Done in this repository

- [x] Functional ED path: scaling, z-normalization, UPAA, Block, Envelope, static USI, exact Top-K.
- [x] Production pruning left disabled. Formal prune counters are zero.
- [x] Algorithm 2 left unimplemented.
- [x] Formal runs E2, E3, E4, E5, E6, E9, and E10 completed and documented.
- [x] Six E9 bind failures retained.
- [x] F1–F8 regenerated from the raw CSVs, with PNG, PDF, and `figures/provenance.json`.
- [x] E10 overlap fields distinguish an exact source window from a partial overlap.
- [x] English `README.md` with the commands that exist in this tree.
- [x] English report draft: `docs/drafts/report.md`. This is a historical draft, not the final course submission.
- [x] Evidence map: `docs/reproducibility/report_evidence.md`.
- [x] Original architecture drawing: `docs/design/architecture.svg`.
- [x] Video script and shot list. No recording.
- [x] Full pytest on `b13d7fd5762976db23b2ee96aabc5af55c417117`: 0 failed, 409 passed, 1 skipped, 1 warning. The skip is WinError 1314. The warning is the deliberate duplicate zip member.
- [x] Smoke `validate` and `bench` were executed.
- [x] Small processed GAP prefixes are in the tree with a CC BY 4.0 notice. The raw zip is not.
- [x] `CIVET_experiment_evidence.zip` is the redacted formal-result archive: 1,268,761 bytes, SHA256 `e0329c2804aca4b9aaaa6cb34544768899ae5462f7775fafbf98f1515984b290`. Original `results/formal` was not edited. Redacted bytes can differ from the original provenance hashes.

## Owner must fill in

- [ ] Legal names and undergraduate majors of the actual members.
- [ ] Course identifier, used in the PDF file name `XXXX-report.pdf`.
- [ ] Course AI-use policy and the disclosure the owner is willing to sign.
- [ ] Repository URL after the owner chooses a host. Do not push until that choice is explicit.
- [ ] Release commit or tag that matches the submitted tree.
- [ ] Video URL after a 5–8 minute English recording has been uploaded and opened in a separate browser session.
- [ ] Confirmation that reviewers can obtain `CIVET_experiment_evidence.zip` and that its SHA256 matches `docs/reproducibility/release_checkpoint.md`.

## Owner must verify before calling the package final

- [ ] A clean checkout installs from `requirements-lock.txt`, runs `pytest`, and runs `configs/smoke.json`.
- [ ] The report PDF is opened and the nine required sections are present.
- [ ] Every number in the PDF still matches `figures/summary_stats.csv` or the cited run CSV.
- [ ] The video duration is between 5 and 8 minutes.
- [ ] The repository and video links work outside the owner's account.
- [ ] The local approval file is not described as permission for a different machine.
- [ ] Independent human review stays `NOT_PERFORMED` unless a second person actually reviews the work.
