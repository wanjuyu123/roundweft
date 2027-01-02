# Roundweft

Roundweft tracks changes in research projects that use AI agents. It reads the files in your project folder and builds an offline HTML report, independently of the agent’s chat history.

You can trace a change in a results table to a particular commit, see which code changed alongside it, and compare what your notes said before and after.

[![Watch the Roundweft demo. The score rose from 0.72 to 0.81 and then returned to 0.72.](docs/demo/Roundweft-Wide-EN.png)](https://wanjuyu123.github.io/roundweft/demo/watch.html)

**[Watch the demo](https://wanjuyu123.github.io/roundweft/demo/watch.html)** · [Try the sample project (ZIP)](https://github.com/wanjuyu123/roundweft/releases/download/v0.0.19-preview.3/Verify-Roundweft.zip) · [Install Roundweft](#quick-start-basic)

Extract the ZIP outside a Git repository and open `START.html`. The guide includes a Git exercise like the one in the video and a folder exercise you can try without Git. Both use fictional data.

## Download Roundweft v0.0.19 Preview 3

**[Windows x64 installer](https://github.com/wanjuyu123/roundweft/releases/download/v0.0.19-preview.3/Roundweft-0.0.19-preview.3-windows-x64.msi)** · [Python / CLI](https://github.com/wanjuyu123/roundweft/releases/download/v0.0.19-preview.3/roundweft-0.0.19.dev2-py3-none-any.whl) · [Installation guide](#quick-start-basic) · [Release notes and checksums](https://github.com/wanjuyu123/roundweft/releases/tag/v0.0.19-preview.3)

On Windows, choose the installer to open a project without setting up Python. Choose the CLI for macOS, Linux, automation or optional agent audits.

Explore the interactive example in [English](https://wanjuyu123.github.io/roundweft/demo/tour.html), [Español](https://wanjuyu123.github.io/roundweft/demo/tour-es.html) or [简体中文](https://wanjuyu123.github.io/roundweft/demo/tour-zh.html).

## Following one result through twelve revisions

In a fictional study of job training and employment, a researcher notices that the estimated effect has changed. The history shows something the latest table alone cannot tell us. The estimate was missing for one round before it returned to its original value.

<details>
<summary>View the twelve-round chart and reports</summary>

[![Chart of the treatment estimate across twelve rounds. The cell is blank in round 6 and returns to 0.15 in round 7.](docs/assets/tour-en.png)](https://wanjuyu123.github.io/roundweft/demo/tour.html#r06)

Open the original example report in [English](https://wanjuyu123.github.io/roundweft/demo/history-en.html#research-history) or [Chinese](https://wanjuyu123.github.io/roundweft/demo/history.html#research-history) to check the files and rows behind the chart. The version shown in the example identifies the build that generated it.

</details>

## Quick start: Basic

Basic runs locally without an account, API key or model. Choose one of the following options.

### Windows desktop

Download the [Windows x64 installer](https://github.com/wanjuyu123/roundweft/releases/download/v0.0.19-preview.3/Roundweft-0.0.19-preview.3-windows-x64.msi). This preview is unsigned. [Verify the download](docs/desktop.md#install-the-windows-preview), then open the file and select **Install**.

Start **Roundweft**, select **Browse**, choose your project folder and select **Generate report**. The report opens in your browser. Use **Last report** to reopen it without updating the baseline.

### Python / CLI

Use Python 3.11 or later. Both downloads use the same Roundweft code. The package and the app display `0.0.19.dev2`, the internal build number for Preview 3.

```bash
python -m pip install https://github.com/wanjuyu123/roundweft/releases/download/v0.0.19-preview.3/roundweft-0.0.19.dev2-py3-none-any.whl
```

Replace `./my-research` with the path to your project folder.

```bash
python -m roundweft monitor "./my-research" --basic --language en
```

If the command stops for confirmation (exit code 2), review the proposed grouping. If it looks right, repeat the command with `--accept-inferred`. No report is written until you confirm.

After a successful run, open **`.roundweft/basic/report.html`** in the project folder. Run the command again to update it. Omit `--language en` for the original Chinese layout. Both views use the same observations and preserve source text. Spanish is available in the guide.

### Reading your first report

- **With Git**, Roundweft uses commits as approximate research rounds and shows uncommitted changes separately.
- **Without Git**, the first run saves a baseline. The [folder timeline](docs/desktop.md#reading-an-existing-folder) groups files by dates in their paths and checks compatible manifests and review logs. Run again after a change to compare files. If the CLI asks for confirmation, review the proposed grouping before adding `--accept-inferred`.

The desktop app and CLI keep separate baselines. Use the same interface for repeat runs. Desktop reports live under `%LOCALAPPDATA%\Roundweft\Projects`. The CLI defaults to `.roundweft/` inside your project. Keep both private and add `.roundweft/` to your project's `.gitignore`. Reports and baselines can contain research notes, local paths and copies of data. [Storage and exclusions](docs/security-and-storage.md)

## What you can check

| Question | What to look for |
|---|---|
| Did an estimate change when someone sorted the table? | Values before and after, matched by row. Uncertain matches are flagged. |
| Did a result disappear? | Empty cells, removed rows or columns, deleted tables and values that returned. |
| Did the model change? | Python definitions and calls such as `fit` and `predict`. Code alone cannot confirm execution. |
| Did the conclusion change? | Passages with possible changes in wording, shown side by side for you to check. |

Basic supports CSV, TSV, TAB, the first sheet of Excel workbooks, Stata DTA 117/118, and selected JSON and Markdown layouts. [Format details and screenshots](docs/reference.md#basic-report-and-format-coverage)

## Optional semantic audit

You can ask a separate agent to interpret the selected files. Roundweft checks cited locations and explicit numeric assertions against the available evidence. The external agent may send material to its provider. Review the file scope and historical access settings before enabling it. For projects inside a Git repository, install Git so Roundweft can apply ignore rules to the snapshot.

[Audit setup](docs/monitor.md) · [Supported agents](docs/agent-adapters.md) · [How the two modes work](docs/reference.md#how-it-works)

## Scope and limits

Roundweft records changes. You decide what they mean for the study. An event can go unreported if the relevant file format is unsupported or a historical version is unavailable.

In a [test of six synthetic projects](docs/heldout-v017.md), the v0.0.17 core found **82 of 107** expected events, with one false positive. It found 80 of 82 events in supported formats and only 2 of 25 in unfamiliar formats. This internal test did not score the wording candidates or the summary. Results on your files may differ.

[Five public repositories (v0.0.14 study and v0.0.15 follow-up)](docs/public-project-validation.md) · [Direct agent comparison](docs/heldout-v017.md#7-直接-codex-对比) · [Earlier evaluations](docs/reference.md#validation-snapshot)

[Version history and reproducibility](docs/versions.md) · [Security reporting](SECURITY.md)

## Feedback and documentation

[Report a missed change or false alarm](https://github.com/wanjuyu123/roundweft/issues/new/choose) with a small, fictional example. Please leave private files and reports off GitHub.

[Basic guide](docs/basic-mode.md) · [Commands](docs/reference.md#commands) · [Full documentation](docs/reference.md#documentation)

## Contributors

[wanjuyu123](https://github.com/wanjuyu123) designed and maintains Roundweft.
ChatGPT and DeepSeek assisted with implementation, testing, documentation and design review.

## License

MIT. See [`LICENSE`](LICENSE).
