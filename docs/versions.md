# Versions and evidence

We retained v0.0.17 as the first download in the [release list](https://github.com/wanjuyu123/roundweft/releases). We removed earlier Alpha downloads and tags while keeping the public commits. References to v0.0.9–v0.0.11 describe development before the first public snapshot.

| Version | Source | What the evidence covers |
|---|---|---|
| v0.0.12 | [47d7459](https://github.com/wanjuyu123/roundweft/tree/47d7459) | First public snapshot |
| v0.0.13 | [0cc6dac](https://github.com/wanjuyu123/roundweft/tree/0cc6dac) | Labelled research statements |
| v0.0.14 | [545fcda](https://github.com/wanjuyu123/roundweft/tree/545fcda) | [Five public repositories](public-project-validation.md), with historical views in 284 of 736 rounds |
| v0.0.15 | [ac0ddb6](https://github.com/wanjuyu123/roundweft/tree/ac0ddb6) | [Controlled experiment](controlled-experiment-pilot.md). Selected repository rechecks used a development copy before release. |
| v0.0.16 | [1e4daf4](https://github.com/wanjuyu123/roundweft/tree/1e4daf4) | [18 of 81 events](heldout-v016.md#8-reproduce) on the original synthetic benchmark |
| v0.0.17 | [ddf4c44](https://github.com/wanjuyu123/roundweft/tree/ddf4c44) | [82 of 107 events](heldout-v017.md) on a different synthetic benchmark, with one false positive |
| v0.0.18 | [Release](https://github.com/wanjuyu123/roundweft/releases/tag/v0.0.18) | Report consistency, an English Basic view, packaging and documentation |
| v0.0.19 Preview 1 | [Release](https://github.com/wanjuyu123/roundweft/releases/tag/v0.0.19-preview.1) | Windows desktop and Python CLI, both reporting build `0.0.19.dev0`. Folder timelines and checks of compatible manifests and logs. No new accuracy benchmark. |
| v0.0.19 Preview 2 | [Release](https://github.com/wanjuyu123/roundweft/releases/tag/v0.0.19-preview.2) | Windows and Python build 0.0.19.dev1. Project boundaries, snapshot previews, historical access controls and report corrections. No new accuracy benchmark. |
| v0.0.19 Preview 3 | [Release](https://github.com/wanjuyu123/roundweft/releases/tag/v0.0.19-preview.3) | Windows and Python build 0.0.19.dev2. More credential paths excluded, Git ignore rules for subprojects and clearer history warnings. No new accuracy benchmark. |

## Reading the results

Use a separate checkout for each [historical replay](release-readiness.md#historical-benchmarks). The adapters load code from the checkout. Running the old adapter with a newer core changes the experiment.

The project team developed both synthetic benchmarks. The two scores use different examples and denominators. Neither is a measure of accuracy on a new research project. The v0.0.17 benchmark covers structured events including numeric changes, file restoration and Python model changes. Narrative candidates, the report digest and parameter additions and deletions fall outside that score.

The [direct Codex comparison](heldout-v017.md#7-直接-codex-对比) used a 41-event subset in one run. The report describes the result and its limits. Raw model outputs remain local. The v0.0.18 release does not claim new benchmark scores or another five-repository study.
