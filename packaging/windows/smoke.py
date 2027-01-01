"""Install, upgrade, smoke-test and uninstall on a disposable Windows CI runner."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import winreg

from build_msi import build, PACKAGE, VERSION


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def msi(action, package):
    log = package.with_suffix("." + action + ".log")
    result = subprocess.run(["msiexec.exe", "/" + action, str(package), "/qn",
                             "/norestart", "/L*v", str(log)], timeout=120)
    if result.returncode:
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            if "Return value 3" in line or "Error " in line:
                print(line[:300])
        raise RuntimeError(f"Windows Installer {action} failed: {result.returncode}")


def smoke():
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted",
            "This test is only for disposable GitHub-hosted runners")
    base = Path(os.environ["LOCALAPPDATA"])
    app = base / "Programs/Roundweft/Roundweft.exe"
    link = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Roundweft.lnk"
    reports = base / "Roundweft/Projects/synthetic"
    require(not any(p.exists() for p in (app.parent, link, reports)), "Expected a clean runner")
    reports.mkdir(parents=True)
    marker = reports / "preserve.txt"
    marker.write_bytes(b"fictional baseline")
    candidate = Path("build/windows", PACKAGE).resolve()
    original = Path("build/desktop/Roundweft.exe")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        prior = tmp / "prior.msi"
        payload = tmp / "Roundweft.exe"
        payload.write_bytes(b"earlier synthetic payload")
        build(payload, prior, "0.0.18")
        msi("i", prior)
        require(app.read_bytes() == payload.read_bytes(), "Earlier package did not install")
        msi("i", candidate)
        require(hashlib.sha256(app.read_bytes()).digest() == hashlib.sha256(original.read_bytes()).digest(),
                "Upgrade payload differs")
        require(link.is_file(), "Missing Start menu shortcut")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Roundweft\Desktop") as key:
            require(winreg.QueryValueEx(key, "Version")[0] == VERSION, "Wrong installed version")
        subprocess.run([str(app), "--self-test"], check=True, timeout=90)
        msi("x", candidate)
        require(not app.exists() and not link.exists(), "Uninstall left the executable or shortcut")
        require(marker.read_bytes() == b"fictional baseline", "Saved data changed")
        msi("i", candidate)
        subprocess.run([str(app), "--self-test"], check=True, timeout=90)
        msi("x", candidate)
        require(marker.read_bytes() == b"fictional baseline", "Clean uninstall removed data")


if __name__ == "__main__":
    smoke()
