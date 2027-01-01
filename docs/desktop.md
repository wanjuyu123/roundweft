# Windows desktop preview

Open **Roundweft.exe** and select **English** or **简体中文**. Choose **View sample** to read the fictional study without opening your files. No Python installation or model account is needed for the standalone application.

1. Select **Browse** and choose a single research project.
2. Select **Generate report**. Review any proposed grouping before accepting it. Your default browser opens the local report.
3. Edit your project and run the report again. Select **Last report** to read it without refreshing the baseline.

An existing Git installation enables commit history. For ordinary folders the first run saves a baseline. File dates can only suggest rounds. This preview runs on demand and does not watch the folder in the background.

Reports and copies of selected material are private. Use **Show saved files** to locate them under `%LOCALAPPDATA%\Roundweft\Projects`. The desktop baseline is keyed to the project path. Moving the project starts a separate history. This directory is independent of the command line's default `.roundweft` folder. The interface only runs Basic. Semantic audit stays in the CLI.

## Build locally

From the repository root on 64-bit Windows, use CPython 3.12 with Tcl/Tk and a separate build environment with PyInstaller 6.22.3. In PowerShell run

```powershell
$base = python -c "import sys; print(sys.base_prefix)"
python -m PyInstaller --onefile --windowed --noupx --icon NONE --name Roundweft --distpath build/desktop --workpath build/freeze --specpath build --paths "$PWD" --add-data "$PWD/docs/demo/history-en.html;docs/demo" --add-data "$PWD/docs/demo/history.html;docs/demo" --add-data "$PWD/LICENSE;licenses/Roundweft" --add-data "$base/LICENSE.txt;licenses/Python" --add-data "$base/tcl/tk8.6/license.terms;licenses/Tk" roundweft/desktop.py
python -m unittest tests.test_desktop tests.test_basic_report tests.test_report_consistency
$check = Start-Process -FilePath ".\build\desktop\Roundweft.exe" -ArgumentList "--self-test" -WindowStyle Hidden -Wait -PassThru
$check.ExitCode
```

The self-test generates both views using temporary fictional data. Exit code 0 indicates success. The local preview is unsigned.
