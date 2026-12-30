import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from roundweft.pack import (
    DEFAULT_EXCLUDES as PACK_DEFAULT_EXCLUDES,
    DEFAULT_SENSITIVE_EXCLUDES as PACK_SENSITIVE_EXCLUDES,
    pack_project,
    verify_pack,
)
from roundweft.safety import (
    ADVISORY_KEYWORDS,
    BASE_EXCLUDES,
    DEFAULT_EXCLUDES,
    DEFAULT_SENSITIVE_EXCLUDES,
    ScopeError,
    advisory_keywords,
    build_excludes,
    matches_default_sensitive,
    matches_pattern,
    scan_scope,
    state_dir_exclude_pattern,
)

ROOT = Path(__file__).resolve().parents[1]


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "roundweft", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )


def write_tree(root: Path, files: dict[str, str]) -> None:
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")


NORMAL_FILES = {
    "README.md": "Research notes\n",
    "analysis.py": "print('analysis')\n",
    "data.csv": "x,y\n1,2\n",
    "notes/round-01.md": "Round one\n",
    "notes/interview_notes.md": "Interview notes\n",
    "private/notes.md": "Confidential thoughts\n",
    "participant_list.csv": "id,name\n1,A\n",
    "未发表.md": "未发表草稿\n",
}

BASE_EXCLUDED_FILES = {
    ".git/config": "private git config\n",
    "sub/.git/config": "nested git config\n",
    ".roundweft/state.json": "{}\n",
    "deep/.roundweft/state.json": "{}\n",
    "__pycache__/x.pyc": "cache\n",
    "sub/__pycache__/y.pyc": "cache\n",
    "pkg/__pycache__/notes.txt": "cache metadata\n",
}

SENSITIVE_FILES = {
    # environment and credential/config files, root and nested
    ".env": "TOKEN=secret\n",
    "sub/.env": "TOKEN=secret\n",
    "private/.env": "TOKEN=secret\n",
    ".env.local": "TOKEN=secret\n",
    ".env.example": "TOKEN=example\n",
    ".envrc": "export TOKEN=secret\n",
    ".netrc": "machine example login x password y\n",
    ".git-credentials": "https://user:pass@example.invalid\n",
    ".npmrc": "//registry/:_authToken=secret\n",
    ".pypirc": "[pypi]\npassword=secret\n",
    ".pgpass": "host:5432:*:user:pass\n",
    ".my.cnf": "[client]\npassword=secret\n",
    "credentials.json": "{}\n",
    "credential.json": "{}\n",
    "secrets.json": "{}\n",
    "secrets.yaml": "token: secret\n",
    "sub/secrets.yml": "token: secret\n",
    "secrets.toml": "token = 'secret'\n",
    "secrets.ini": "[x]\n",
    "service-account-prod.json": "{}\n",
    "client_secret_abc.json": "{}\n",
    "token.json": "{}\n",
    "tokens.json": "[]\n",
    "auth.json": "{}\n",
    # private keys and certificate material
    "server.key": "secret\n",
    "cert.pem": "secret\n",
    "bundle.p12": "secret\n",
    "bundle.pfx": "secret\n",
    "store.jks": "secret\n",
    "app.keystore": "secret\n",
    "key.ppk": "secret\n",
    "vault.kdbx": "secret\n",
    "id_rsa": "secret\n",
    "id_ed25519": "secret\n",
    "id_ecdsa": "secret\n",
    "id_dsa": "secret\n",
    "keys/id_rsa.pub": "public\n",
    # credential/config directories at root and nested
    ".ssh/id_rsa": "secret\n",
    "home/.ssh/id_ed25519": "secret\n",
    ".aws/credentials": "[default]\n",
    "sub/.aws/config": "[default]\n",
    ".gnupg/private-keys-v1.d/x": "secret\n",
    ".kube/config": "secret\n",
    "sub/.kube/config": "secret\n",
    ".docker/config.json": "{}\n",
    "home/.docker/config.json": "{}\n",
    ".config/gcloud/credentials.db": "secret\n",
    "sub/.config/gcloud/x": "secret\n",
    ".azure/accessTokens.json": "{}\n",
    ".claude/settings.local.json": "{}\n",
    "sub/.codex/auth.json": "{}\n",
    ".gemini/oauth_creds.json": "{}\n",
    # tooling caches and virtual environments
    "node_modules/pkg/index.js": "module.exports = 1\n",
    "web/node_modules/x/index.js": "module.exports = 1\n",
    ".venv/lib/site.py": "x = 1\n",
    "sub/.venv/lib/site.py": "x = 1\n",
    "venv/bin/python": "x\n",
    "sub/venv/lib/x.py": "x = 1\n",
    ".pytest_cache/v/cache/nodeids": "[]\n",
    "sub/.pytest_cache/x": "x\n",
    ".mypy_cache/3.12/x": "x\n",
    "sub/.mypy_cache/x": "x\n",
    ".ipynb_checkpoints/a-checkpoint.ipynb": "{}\n",
    "sub/.ipynb_checkpoints/a.ipynb": "{}\n",
}


def make_project(root: Path) -> Path:
    project = root / "project"
    project.mkdir()
    write_tree(project, {**NORMAL_FILES, **BASE_EXCLUDED_FILES, **SENSITIVE_FILES})
    return project


class DefaultPatternTests(unittest.TestCase):
    def test_required_patterns_are_exported_from_safety_and_pack(self):
        required_sensitive = (
            ".env",
            ".env.*",
            ".envrc",
            ".env.local",
            ".netrc",
            ".git-credentials",
            ".npmrc",
            ".pypirc",
            ".pgpass",
            ".my.cnf",
            "credentials.json",
            "credential.json",
            "secrets.json",
            "secrets.yaml",
            "secrets.yml",
            "secrets.toml",
            "secrets.ini",
            "service-account*.json",
            "client_secret*.json",
            "token.json",
            "tokens.json",
            "auth.json",
            "*.pem",
            "*.key",
            "*.p12",
            "*.pfx",
            "*.jks",
            "*.keystore",
            "*.ppk",
            "*.kdbx",
            "id_rsa*",
            "id_ed25519*",
            "id_ecdsa*",
            "id_dsa*",
            ".ssh/**",
            ".aws/**",
            ".gnupg/**",
            ".kube/**",
            ".docker/config.json",
            ".config/gcloud/**",
            ".azure/**",
            ".claude/**",
            ".codex/**",
            ".gemini/**",
            ".venv/**",
            "venv/**",
            "node_modules/**",
            ".pytest_cache/**",
            ".mypy_cache/**",
            ".ipynb_checkpoints/**",
        )
        for pattern in required_sensitive:
            self.assertIn(pattern, DEFAULT_SENSITIVE_EXCLUDES, pattern)
        for pattern in (".git/**", ".roundweft/**", "__pycache__/**", "*.pyc"):
            self.assertIn(pattern, BASE_EXCLUDES)
            self.assertIn(pattern, DEFAULT_EXCLUDES)
        self.assertEqual(DEFAULT_EXCLUDES, BASE_EXCLUDES + DEFAULT_SENSITIVE_EXCLUDES)
        # pack re-exports the same defaults instead of keeping a second copy.
        self.assertEqual(PACK_DEFAULT_EXCLUDES, DEFAULT_EXCLUDES)
        self.assertEqual(PACK_SENSITIVE_EXCLUDES, DEFAULT_SENSITIVE_EXCLUDES)

    def test_matcher_matches_root_nested_and_windows_paths(self):
        # Basename patterns apply at any depth.
        for relative in (".env", "sub/.env", "a/b/.env"):
            self.assertTrue(matches_pattern(relative, ".env"))
        for relative in (".env.local", "sub/.env.local", ".env.example"):
            self.assertTrue(matches_pattern(relative, ".env.*"))
        self.assertTrue(matches_pattern("notes/debug.log", "*.log"))
        self.assertFalse(matches_pattern("README.md", "*.log"))
        # Root-anchored directory globs and recursive ** segments.
        self.assertTrue(matches_pattern("notes/a.md", "notes/**"))
        self.assertTrue(matches_pattern("notes/deep/a.md", "notes/**"))
        self.assertFalse(matches_pattern("other/notes/a.md", "notes/**"))
        self.assertTrue(matches_pattern("notes/a.md", "notes/*.md"))
        self.assertFalse(matches_pattern("notes/deep/a.md", "notes/*.md"))
        self.assertTrue(matches_pattern("a/b/c.md", "**/*.md"))
        self.assertTrue(matches_pattern("c.md", "**/*.md"))
        self.assertFalse(matches_pattern("c.txt", "**/*.md"))
        # Sensitive directory globs cover both root and nested locations.
        self.assertTrue(matches_pattern(".ssh/id_rsa", ".ssh/**"))
        self.assertTrue(matches_pattern("a/.ssh/id_rsa", "**/.ssh/**"))
        self.assertTrue(matches_pattern(".ssh/id_rsa", "**/.ssh/**"))
        self.assertFalse(matches_pattern("sub/.ssh/id_rsa", ".ssh/**"))
        self.assertTrue(matches_pattern("home/.docker/config.json", "**/.docker/config.json"))
        self.assertFalse(matches_pattern("home/.docker/other.json", "**/.docker/config.json"))
        # Windows separators in either paths or patterns are normalised.
        self.assertTrue(matches_pattern("sub\\.env", ".env"))
        self.assertTrue(matches_pattern("notes\\deep\\a.md", "notes/**"))
        self.assertTrue(matches_pattern("notes/deep/a.md", "notes\\**"))
        self.assertTrue(matches_pattern("a\\.ssh\\id_rsa", "**/.ssh/**"))
        # User patterns stay case-sensitive; sensitive defaults are case-insensitive.
        self.assertFalse(matches_pattern("sub/.ENV", ".env"))
        self.assertTrue(matches_pattern("sub/.ENV", ".env", ignore_case=True))

    def test_default_sensitive_paths_table(self):
        for relative in SENSITIVE_FILES:
            self.assertTrue(matches_default_sensitive(relative), relative)
        extra_sensitive = (
            ".ENV",
            "Sub/Secrets.YAML",
            "CERT.PEM",
            "ID_RSA",
            ".env.production",
            ".SSH/id_rsa",
            "deep/a/b/.aws/credentials",
            "deep/a/b/.kube/config",
            "x/y/node_modules/z/index.js",
            "nested/.venv/bin/python",
            "foo/bar/.config/gcloud/application_default_credentials.json",
            "a/b/.docker/config.json",
            "a/b/.claude/settings.json",
            "a/b/.codex/config.toml",
            "a/b/.gemini/settings.json",
            "a/b/.gnupg/pubring.kbx",
            "a/b/.azure/msal_token_cache.json",
        )
        for relative in extra_sensitive:
            self.assertTrue(matches_default_sensitive(relative), relative)
        # Ordinary research files, and files that merely earn an advisory, are
        # never excluded by the sensitive defaults.
        ordinary = (
            *NORMAL_FILES,
            "environment.yml",
            "config.yaml",
            "requirements.txt",
            "data/raw.dta",
            "survey.xlsx",
            "figures/plot.png",
            "docs/paper.pdf",
            "src/main.py",
            "Makefile",
            "Dockerfile",
            ".gitignore",
        )
        for relative in ordinary:
            self.assertFalse(matches_default_sensitive(relative), relative)

    def test_advisory_keywords(self):
        self.assertIn("未发表", ADVISORY_KEYWORDS)
        self.assertIn("受试者", ADVISORY_KEYWORDS)
        self.assertEqual(advisory_keywords("private/notes.md"), ["private"])
        self.assertEqual(advisory_keywords("participant_list.csv"), ["participant"])
        self.assertEqual(advisory_keywords("未发表.md"), ["未发表"])
        self.assertEqual(
            advisory_keywords("interviews/transcript.txt"), ["interview", "transcript"]
        )
        self.assertEqual(advisory_keywords("notes/round-01.md"), [])
        self.assertEqual(advisory_keywords("保密/初稿.md"), ["保密"])
        self.assertEqual(advisory_keywords("受试者名单.csv"), ["受试者"])


class ScopeScanTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.project = make_project(self.root)

    def test_default_scan_reports_sensitive_excluded_advisories_and_top_level(self):
        scan = scan_scope(self.project)
        self.assertEqual(scan["scope_version"], "0.1")
        self.assertEqual(scan["included_files"], sorted(NORMAL_FILES))
        self.assertEqual(scan["total_files"], len(NORMAL_FILES))
        expected_bytes = sum(len(text.encode("utf-8")) for text in NORMAL_FILES.values())
        self.assertEqual(scan["total_bytes"], expected_bytes)

        # Every secret-like file would have been included absent the defaults.
        self.assertEqual(scan["excluded_sensitive"], sorted(SENSITIVE_FILES))
        self.assertIn(".env", scan["excluded_sensitive"])
        self.assertIn("sub/.env", scan["excluded_sensitive"])
        self.assertIn("private/.env", scan["excluded_sensitive"])
        self.assertIn(".ssh/id_rsa", scan["excluded_sensitive"])
        self.assertIn(".aws/credentials", scan["excluded_sensitive"])
        self.assertIn("secrets.yaml", scan["excluded_sensitive"])
        self.assertIn("server.key", scan["excluded_sensitive"])
        # Safe default: templates such as .env.example are excluded too.
        self.assertIn(".env.example", scan["excluded_sensitive"])
        self.assertTrue(any(".env.example" in note for note in scan["notes"]))
        self.assertEqual(list(DEFAULT_SENSITIVE_EXCLUDES), scan["default_sensitive_excludes"])
        self.assertEqual(list(DEFAULT_EXCLUDES), scan["default_excludes"])
        self.assertEqual(list(DEFAULT_EXCLUDES), scan["exclude"])
        self.assertIsNone(scan["state_dir_exclude"])

        # Structural defaults are not misreported as sensitive exclusions.
        for relative in BASE_EXCLUDED_FILES:
            self.assertNotIn(relative, scan["included_files"])
            self.assertNotIn(relative, scan["excluded_sensitive"])

        # Advisory files stay in scope and are reported with reasons.
        advisory_paths = [item["path"] for item in scan["advisories"]]
        self.assertEqual(
            advisory_paths,
            sorted(
                [
                    "notes/interview_notes.md",
                    "participant_list.csv",
                    "private/notes.md",
                    "未发表.md",
                ]
            ),
        )
        for item in scan["advisories"]:
            self.assertIn(item["path"], scan["included_files"])
            self.assertTrue(item["keywords"])
            for keyword in item["keywords"]:
                self.assertIn(keyword, item["reason"])
        self.assertTrue(all(isinstance(item, dict) for item in scan["advisories"]))

        groups = {(item["kind"], item["name"]): item for item in scan["top_level"]}
        expected_groups = {}
        for relative, text in NORMAL_FILES.items():
            name = relative.split("/", 1)[0]
            kind = "directory" if "/" in relative else "file"
            group = expected_groups.setdefault(
                (kind, name), {"name": name, "kind": kind, "files": 0, "bytes": 0}
            )
            group["files"] += 1
            group["bytes"] += len(text.encode("utf-8"))
        self.assertEqual(groups, expected_groups)
        self.assertEqual(
            [(item["kind"], item["name"]) for item in scan["top_level"]],
            [
                ("directory", "notes"),
                ("directory", "private"),
                ("file", "README.md"),
                ("file", "analysis.py"),
                ("file", "data.csv"),
                ("file", "participant_list.csv"),
                ("file", "未发表.md"),
            ],
        )
        self.assertEqual(sum(item["files"] for item in scan["top_level"]), scan["total_files"])
        self.assertEqual(sum(item["bytes"] for item in scan["top_level"]), scan["total_bytes"])

        # JSON-safe and free of absolute local paths.
        text = json.dumps(scan, ensure_ascii=False)
        self.assertNotIn(str(self.project), text)
        self.assertNotIn(str(self.root), text)
        self.assertEqual(scan["warnings"], [])

    def test_scan_matches_pack_manifest_files_and_bytes(self):
        bundle = self.root / "bundle"
        manifest = pack_project(self.project, bundle)
        scan = scan_scope(self.project)
        self.assertEqual(
            [entry["path"] for entry in manifest["files"]], scan["included_files"]
        )
        self.assertEqual(manifest["file_count"], scan["total_files"])
        self.assertEqual(manifest["total_bytes"], scan["total_bytes"])
        self.assertEqual(manifest["exclude"], scan["exclude"])
        self.assertEqual(manifest["warnings"], scan["warnings"])
        verify_pack(bundle)

    def test_scan_matches_pack_with_include_exclude_and_custom_state_dir(self):
        state_dir = self.project / "monitor-state"
        write_tree(
            self.project,
            {
                "notes/debug.log": "temporary\n",
                "monitor-state/state.json": "{}\n",
                "monitor-state/run/.env": "TOKEN=state-secret\n",
                "monitor-state/objects/aa/bb": "object bytes\n",
            },
        )
        user_excludes = ("*.log",)
        effective = build_excludes(
            self.project, exclude=user_excludes, state_dir=state_dir
        )
        self.assertIn("monitor-state/**", effective)
        self.assertEqual(effective[: len(DEFAULT_EXCLUDES)], list(DEFAULT_EXCLUDES))

        # Passing the effective list (defaults included) keeps sensitive
        # reporting intact and matches the pack manifest list exactly.
        scan = scan_scope(self.project, exclude=effective)
        self.assertEqual(scan["excluded_sensitive"], sorted(SENSITIVE_FILES))
        self.assertNotIn("notes/debug.log", scan["included_files"])
        self.assertNotIn("notes/debug.log", scan["excluded_sensitive"])
        for state_file in (
            "monitor-state/state.json",
            "monitor-state/run/.env",
            "monitor-state/objects/aa/bb",
        ):
            self.assertNotIn(state_file, scan["included_files"])
            self.assertNotIn(state_file, scan["excluded_sensitive"])
        self.assertIsNone(scan["state_dir_exclude"])

        bundle = self.root / "bundle-filtered"
        manifest = pack_project(self.project, bundle, exclude=effective)
        self.assertEqual(
            [entry["path"] for entry in manifest["files"]], scan["included_files"]
        )
        self.assertEqual(manifest["total_bytes"], scan["total_bytes"])
        self.assertEqual(manifest["exclude"], scan["exclude"])
        self.assertFalse(
            any(entry["path"].startswith("monitor-state/") for entry in manifest["files"])
        )
        verify_pack(bundle)

        # The same scope via state_dir= (raw user excludes) is identical.
        scan_via_state = scan_scope(
            self.project, exclude=user_excludes, state_dir=state_dir
        )
        self.assertEqual(scan_via_state["included_files"], scan["included_files"])
        self.assertEqual(scan_via_state["excluded_sensitive"], scan["excluded_sensitive"])
        self.assertEqual(scan_via_state["exclude"], effective)
        self.assertEqual(scan_via_state["state_dir_exclude"], "monitor-state/**")
        self.assertEqual(scan_via_state["total_bytes"], scan["total_bytes"])

        # Include filters interact with defaults: a sensitive file that the
        # include glob would select is reported as excluded_sensitive and is
        # absent from both the scan scope and the pack manifest.
        include = ("notes/**", "private/**")
        filtered = scan_scope(
            self.project,
            include=include,
            exclude=user_excludes,
            state_dir=state_dir,
        )
        self.assertEqual(
            filtered["included_files"],
            ["notes/interview_notes.md", "notes/round-01.md", "private/notes.md"],
        )
        self.assertEqual(filtered["excluded_sensitive"], ["private/.env"])
        self.assertEqual(
            [item["path"] for item in filtered["advisories"]],
            ["notes/interview_notes.md", "private/notes.md"],
        )
        bundle_filtered = self.root / "bundle-include"
        manifest_filtered = pack_project(
            self.project,
            bundle_filtered,
            include=include,
            exclude=build_excludes(
                self.project, exclude=user_excludes, state_dir=state_dir
            ),
        )
        self.assertEqual(
            [entry["path"] for entry in manifest_filtered["files"]],
            filtered["included_files"],
        )
        self.assertEqual(manifest_filtered["exclude"], filtered["exclude"])
        self.assertEqual(manifest_filtered["total_bytes"], filtered["total_bytes"])
        verify_pack(bundle_filtered)

    def test_include_filter_never_reincludes_sensitive_files(self):
        include = ("private/.env", "secrets.yaml")
        scan = scan_scope(self.project, include=include)
        self.assertEqual(scan["included_files"], [])
        self.assertEqual(scan["excluded_sensitive"], ["private/.env", "secrets.yaml"])
        self.assertEqual(scan["total_files"], 0)
        self.assertEqual(scan["total_bytes"], 0)
        self.assertEqual(scan["top_level"], [])

        bundle = self.root / "bundle-secrets-only"
        manifest = pack_project(self.project, bundle, include=include)
        self.assertEqual(manifest["files"], [])
        self.assertEqual(manifest["file_count"], 0)
        self.assertEqual(manifest["total_bytes"], 0)
        self.assertFalse((bundle / "files").exists())
        self.assertNotIn("TOKEN=secret", (bundle / "pack.json").read_text(encoding="utf-8"))

    def test_external_and_invalid_state_dir_handling(self):
        external = self.root / "external-state"
        self.assertIsNone(state_dir_exclude_pattern(self.project, external))
        self.assertIsNone(state_dir_exclude_pattern(self.project, None))
        default_scan = scan_scope(self.project)
        external_scan = scan_scope(self.project, state_dir=external)
        self.assertEqual(external_scan["included_files"], default_scan["included_files"])
        self.assertEqual(external_scan["excluded_sensitive"], default_scan["excluded_sensitive"])
        self.assertEqual(external_scan["exclude"], default_scan["exclude"])

        # A relative state_dir resolves against the project root.
        self.assertEqual(
            state_dir_exclude_pattern(self.project, "monitor-state"),
            "monitor-state/**",
        )
        self.assertEqual(
            state_dir_exclude_pattern(self.project, self.project / "monitor-state"),
            "monitor-state/**",
        )

        with self.assertRaises(ScopeError):
            state_dir_exclude_pattern(self.project, self.project)
        with self.assertRaises(ScopeError):
            state_dir_exclude_pattern(self.project, "")
        with self.assertRaises(ScopeError):
            build_excludes(self.project, state_dir=self.project)
        with self.assertRaises(ScopeError):
            scan_scope(self.project, state_dir=self.project)
        with self.assertRaises(ScopeError):
            scan_scope(self.root / "missing")
        with self.assertRaises(ScopeError):
            scan_scope(self.project, include="notes/**")
        with self.assertRaises(ScopeError):
            scan_scope(self.project, exclude=[""])


class PackSensitiveDefaultsTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.project = make_project(self.root)

    def test_pack_project_default_manifest_excludes_secret_files(self):
        bundle = self.root / "bundle"
        manifest = pack_project(self.project, bundle)
        paths = sorted(entry["path"] for entry in manifest["files"])
        self.assertEqual(paths, sorted(NORMAL_FILES))
        self.assertEqual(manifest["file_count"], len(NORMAL_FILES))
        self.assertEqual(
            manifest["total_bytes"],
            sum(len(text.encode("utf-8")) for text in NORMAL_FILES.values()),
        )
        self.assertNotIn("dedup", manifest)
        self.assertEqual(
            manifest["exclude"][: len(BASE_EXCLUDES)], list(BASE_EXCLUDES)
        )
        for pattern in DEFAULT_SENSITIVE_EXCLUDES:
            self.assertIn(pattern, manifest["exclude"])
        for relative in SENSITIVE_FILES:
            self.assertNotIn(relative, paths)
        for relative in BASE_EXCLUDED_FILES:
            self.assertNotIn(relative, paths)

        files_root = bundle / "files"
        actual = sorted(
            path.relative_to(files_root).as_posix()
            for path in files_root.rglob("*")
            if path.is_file()
        )
        self.assertEqual(actual, paths)
        self.assertTrue((files_root / "private" / "notes.md").is_file())
        self.assertTrue((files_root / "未发表.md").is_file())
        self.assertFalse((files_root / ".env").exists())
        self.assertFalse((files_root / "sub" / ".env").exists())
        self.assertFalse((files_root / ".ssh").exists())
        self.assertFalse((files_root / ".aws").exists())
        self.assertFalse((files_root / "node_modules").exists())
        self.assertNotIn(
            "TOKEN=secret", (bundle / "pack.json").read_text(encoding="utf-8")
        )
        verify_pack(bundle)

    def test_pack_cli_default_manifest_excludes_secret_files(self):
        bundle = self.root / "cli-bundle"
        result = run_cli("pack", str(self.project), "--out", str(bundle))
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads((bundle / "pack.json").read_text(encoding="utf-8"))
        paths = sorted(entry["path"] for entry in manifest["files"])
        self.assertEqual(paths, sorted(NORMAL_FILES))
        self.assertNotIn(".env", paths)
        self.assertNotIn("sub/.env", paths)
        self.assertNotIn(".ssh/id_rsa", paths)
        self.assertNotIn(".aws/credentials", paths)
        self.assertNotIn("secrets.yaml", paths)
        self.assertNotIn("server.key", paths)
        self.assertNotIn("dedup", manifest)
        self.assertIn("README.md", paths)
        self.assertIn("data.csv", paths)
        verify_pack(bundle)


if __name__ == "__main__":
    unittest.main()
