"""Build a per-user MSI on x64 Windows with the CPython 3.12 standard library."""
import argparse
import hashlib
import msilib as m
from msilib import schema, sequence
from pathlib import Path
import sys
import uuid

UPGRADE = "{F074F08B-AADE-463D-B8B4-312831533415}"
COMPONENT = "{07222C47-CB22-44F5-910B-53DC3B723995}"
PRODUCT = "Roundweft"
# The MSI build field combines patch 19 and preview 03. Preview 2 used 0.0.1902.
VERSION = "0.0.1903"
PACKAGE = "Roundweft-0.0.19-preview.3-windows-x64.msi"


def dialogs(db):
    m.add_data(db, "TextStyle", [
        ("Normal", "Segoe UI", 9, None, 0), ("Heading", "Segoe UI", 13, None, 1)])
    dlg = m.Dialog(db, "Confirm", 50, 50, 330, 164, 3, "Roundweft Setup",
                   "Install", "Install", "Cancel")
    dlg.text("Title", 14, 12, 300, 22, 3, r"{\Heading}Install Roundweft for this account")
    dlg.text("Body", 14, 43, 297, 42, 3, "Windows preview   /   Basic\n\n"
             "Setup adds shortcuts to the Start menu and desktop. Reports stay on this computer.")
    dlg.text("Location", 14, 88, 301, 35, 3, "[AppDir]")
    dlg.line("Divider", 0, 124, 330, 1)
    dlg.pushbutton("Install", 170, 134, 70, 20, 3, "&Install", "Cancel").event("EndDialog", "Return")
    dlg.pushbutton("Cancel", 246, 134, 70, 20, 3, "Cancel", "Install").event("EndDialog", "Exit")
    for name, message in [
        ("ExitDialog", "Setup finished. If installed, open Roundweft from the Start menu or desktop."),
        ("FatalError", "Setup could not finish. Close Roundweft and try again."),
        ("UserExit", "Setup was cancelled."),
    ]:
        dlg = m.Dialog(db, name, 50, 50, 315, 103, 3, "Roundweft Setup", "Close", "Close", "Close")
        dlg.text("Message", 14, 14, 287, 48, 3, message)
        dlg.pushbutton("Close", 230, 70, 70, 20, 3, "Close", "Close").event("EndDialog", "Return")


def build(exe, output, version=VERSION):
    if not m.AMD64 or sys.version_info[:2] != (3, 12):
        raise RuntimeError("Use CPython 3.12 on Windows x64")
    if not exe.is_file() or exe.name != "Roundweft.exe" or output.suffix != ".msi":
        raise ValueError("Expected Roundweft.exe and a .msi destination")
    output.parent.mkdir(parents=True, exist_ok=True)
    code = "{" + str(uuid.uuid5(uuid.UUID(UPGRADE), version)).upper() + "}"
    db = m.init_database(str(output), schema, PRODUCT, code, version, "Roundweft contributors")
    summary = db.GetSummaryInformation(4)
    summary.SetProperty(m.PID_WORDCOUNT, 10)  # compressed, no elevated privileges
    summary.SetProperty(m.PID_PAGECOUNT, 500)
    summary.Persist()
    add = lambda table, rows: m.add_data(db, table, rows)
    add("Property", [
        ("UpgradeCode", UPGRADE), ("DefaultUIFont", "Normal"), ("INSTALLLEVEL", "1"),
        ("ARPNOMODIFY", "1"), ("ARPURLINFOABOUT", "https://github.com/wanjuyu123/roundweft"),
        ("SecureCustomProperties", "OLDERPRODUCTS;NEWERPRODUCTS")])
    add("Upgrade", [(UPGRADE, None, version, None, 0, None, "OLDERPRODUCTS"),
                    (UPGRADE, version, None, None, 2, None, "NEWERPRODUCTS")])
    add("LaunchCondition", [
        ("Installed OR NOT NEWERPRODUCTS", "A newer version of Roundweft is installed."),
        ("Installed OR NOT ALLUSERS", "Run setup for the current user only.")])
    add("Directory", [
        ("TARGETDIR", None, "SourceDir"), ("LocalAppDataFolder", "TARGETDIR", "."),
        ("UserPrograms", "LocalAppDataFolder", "Programs"),
        ("AppDir", "UserPrograms", "ROUNDW~1|Roundweft"),
        ("ProgramMenuFolder", "TARGETDIR", "."), ("DesktopFolder", "TARGETDIR", ".")])
    add("Feature", [("Basic", None, PRODUCT, None, 1, 1, "AppDir", 0)])
    # HKCU key path for the per-user component and non-advertised shortcuts.
    add("Component", [("Application", COMPONENT, "AppDir", 260, None, "UserMarker")])
    add("FeatureComponents", [("Basic", "Application")])
    add("Registry", [("UserMarker", 1, r"Software\Roundweft\Desktop", "Version", version, "Application")])
    add("RemoveFile", [("EmptyDir", "Application", None, "AppDir", 2)])
    add("Shortcut", [(key, directory, "ROUNDW~1|Roundweft", "Application", "[#AppExe]",
                      None, "Open Roundweft Basic", None, None, None, 1, "AppDir")
                     for key, directory in [("Menu", "ProgramMenuFolder"), ("Desktop", "DesktopFolder")]])
    cab = m.CAB("Roundweft.cab")
    index, name = cab.append(str(exe.resolve()), exe.name, "AppExe")
    add("File", [(name, "Application", "ROUNDW~1.EXE|Roundweft.exe", exe.stat().st_size,
                  None, None, 512, index)])
    for table in sequence.tables:
        rows = list(getattr(sequence, table))
        # Resolve related versions before checking the downgrade condition.
        rows = [(action, condition, 300 if action == "LaunchConditions" else n)
                for action, condition, n in rows]
        if table == "InstallUISequence":
            rows.append(("Confirm", "NOT Installed AND NOT REMOVE", 1250))
        if table == "InstallExecuteSequence":
            rows = [(action, condition, 1510 if action == "RemoveExistingProducts" else n)
                    for action, condition, n in rows]
        add(table, rows)
    dialogs(db)
    cab.commit(db)
    db.Commit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--out", type=Path, default=Path("build/windows"))
    args = parser.parse_args()
    output = args.out / PACKAGE
    build(args.exe, output)
    sums = hashlib.sha256(output.read_bytes()).hexdigest() + "  " + output.name + "\n"
    (args.out / "SHA256SUMS.txt").write_bytes(sums.encode("ascii"))
    print(sums)
