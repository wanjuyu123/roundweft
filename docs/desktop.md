# Roundweft v0.0.19 Preview 3 for Windows

[Windows x64 installer](https://github.com/wanjuyu123/roundweft/releases/download/v0.0.19-preview.3/Roundweft-0.0.19-preview.3-windows-x64.msi) · [Setup and verification](#install-the-windows-preview) · [Python / CLI](../README.md#python--cli)

The app and the Python package both display the Preview 3 build number, `0.0.19.dev2`.

Open **Roundweft.exe** and select **English** or **简体中文**. Choose **View sample** to read the fictional study without opening your files. No Python installation or model account is needed for the standalone application.

1. Select **Browse** and choose a single research project.
2. Select **Generate report**. Review any proposed grouping before accepting it. Your default browser opens the local report.
3. Edit your project and run the report again. Select **Last report** to read it without refreshing the baseline.

An existing Git installation enables commit history. For ordinary folders the first run saves a baseline. This preview runs on demand and does not watch the folder in the background.

### Reading an existing folder

Roundweft uses the entire filtered baseline inventory for folder reports, even when only one folder looks like a numbered round. Open a date to see the files grouped under it. Folders with the same date stay separate. A dated folder takes precedence over dates in its children. Ambiguous or missing dates go in the undated group. Filesystem modification dates appear separately under Coverage. None of these dates establishes an iteration count.

When available, **Manifests and logs** shows additional evidence from captured UTF-8 files.

- A JSON manifest can be a record, a list, or a list under `snapshots`. Each record needs an ISO `utc` or offset-aware `timestamp` and a `sha256` map from relative paths to 64-digit hexadecimal hashes. The filename must include a token such as `manifest`, `snapshots` or `checksums`. Paths are interpreted relative to the manifest and matched only to the current inventory. Adjacent records compare shared paths. A missing entry cannot establish deletion. The most recent record is checked against current hashes. Earlier text and the authenticity of dates cannot be recovered from hashes.
- Recognized CSV or TSV logs such as `review_log.csv` need one explicit date field such as `checked_at`, `review_date` or `核对日期`. Counts describe dated rows. The report does not verify the entries.

Only content already copied under Basic's storage rules is parsed, up to 2 MiB per source and 8 MiB total. Unsupported or unavailable candidate files are counted. Changes since the last run are shown separately from these historical clues.

Reports and copies of selected material are private. Use **Show saved files** to locate them under `%LOCALAPPDATA%\Roundweft\Projects`. The desktop baseline is keyed to the project path. Moving the project starts a separate history. This directory is independent of the command line's default `.roundweft` folder. The interface only runs Basic. Semantic audit stays in the CLI.

## Install the Windows preview

Download `Roundweft-0.0.19-preview.3-windows-x64.msi` from the [preview release](https://github.com/wanjuyu123/roundweft/releases/tag/v0.0.19-preview.3). The installer is unsigned. To verify your download, compare the output of `Get-FileHash .\Roundweft-0.0.19-preview.3-windows-x64.msi` to the release's SHA256SUMS.txt before opening it.

Windows Installer uses the numeric build code `0.0.1903` for Preview 3 so it can upgrade Preview 2 in place. The application reports `0.0.19.dev2`.

Close any open copy of Roundweft, double-click the MSI and select **Install**. Open **Roundweft** from the desktop or Start menu. The app is installed under `%LOCALAPPDATA%\Programs\Roundweft` for the current Windows account. Select the same research folder to continue using your desktop baseline. To uninstall, go to **Settings → Apps → Installed apps → Roundweft → Uninstall**. Reports and baselines remain under `%LOCALAPPDATA%\Roundweft\Projects`.

## Build locally

From the repository root on 64-bit Windows, use CPython 3.12 with Tcl/Tk and a separate build environment with PyInstaller 6.22.3. In PowerShell run

```powershell
$base = python -c "import sys; print(sys.base_prefix)"
python -m PyInstaller --onefile --windowed --noupx --icon NONE --name Roundweft --distpath build/desktop --workpath build/freeze --specpath build --paths "$PWD" --add-data "$PWD/docs/demo/history-en.html;docs/demo" --add-data "$PWD/docs/demo/history.html;docs/demo" --add-data "$PWD/LICENSE;licenses/Roundweft" --add-data "$base/LICENSE.txt;licenses/Python" --add-data "$base/tcl/tk8.6/license.terms;licenses/Tk" roundweft/desktop.py
python -m unittest tests.test_desktop tests.test_basic_report tests.test_report_consistency
$check = Start-Process -FilePath ".\build\desktop\Roundweft.exe" -ArgumentList "--self-test" -WindowStyle Hidden -Wait -PassThru
$check.ExitCode
python packaging/windows/build_msi.py build/desktop/Roundweft.exe
```

The self-test generates both views using temporary fictional data. Exit code 0 indicates success. The local preview is unsigned.
