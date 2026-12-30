import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from roundweft.pack import PackError, pack_project, verify_pack
from roundweft.safety import scan_scope

OLD_MANIFEST_KEYS = {
    "pack_version",
    "case_id",
    "algorithm",
    "file_count",
    "total_bytes",
    "contents_copied",
    "include",
    "exclude",
    "warnings",
    "files",
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_project(root: Path, files: dict[str, bytes]) -> Path:
    project = root / "project"
    project.mkdir(parents=True, exist_ok=True)
    for relative, content in files.items():
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return project


def store_object_path(store: Path, content: bytes) -> Path:
    digest = sha256(content)
    return store / digest[:2] / digest


def store_file_relatives(store: Path) -> list[str]:
    if not store.exists():
        return []
    return sorted(
        path.relative_to(store).as_posix()
        for path in store.rglob("*")
        if path.is_file()
    )


class DedupPackTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)

    def test_dedup_writes_each_unique_object_once_and_links_snapshot_files(self):
        readme = b"Research notes\n"
        csv_data = b"x,y\n1,2\n"
        round_note = b"Round one\n"
        project = write_project(
            self.root,
            {
                "README.md": readme,
                "data/one.csv": csv_data,
                "data/duplicate.csv": csv_data,
                "notes/round-01.md": round_note,
            },
        )
        store = self.root / "store"
        snapshot = self.root / "snapshot-1"

        manifest = pack_project(project, snapshot, object_store=store)
        dedup = manifest["dedup"]
        self.assertIs(dedup["enabled"], True)
        self.assertIs(dedup["store_inside_project"], False)
        self.assertIsNone(dedup["store_relative"])
        self.assertEqual(dedup["objects_new"], 3)
        self.assertEqual(dedup["objects_reused"], 0)
        self.assertEqual(dedup["unique_objects"], 3)
        self.assertEqual(dedup["files_linked"], 4)
        self.assertEqual(dedup["files_copied"], 0)
        self.assertIs(dedup["fallback"], False)
        self.assertIsNone(dedup["fallback_reason"])
        self.assertEqual(manifest["warnings"], [])
        self.assertEqual(
            [entry["path"] for entry in manifest["files"]],
            ["README.md", "data/duplicate.csv", "data/one.csv", "notes/round-01.md"],
        )

        expected_objects = sorted(
            f"{sha256(content)[:2]}/{sha256(content)}"
            for content in (readme, csv_data, round_note)
        )
        self.assertEqual(store_file_relatives(store), expected_objects)
        self.assertEqual(len(expected_objects), 3)
        self.assertFalse(any(rel.endswith(".tmp") for rel in store_file_relatives(store)))
        for relative in store_file_relatives(store):
            shard, name = relative.split("/")
            self.assertRegex(shard, r"^[0-9a-f]{2}$")
            self.assertRegex(name, r"^[0-9a-f]{64}$")
            self.assertTrue(name.startswith(shard))

        for entry in manifest["files"]:
            relative = entry["path"]
            content = (project / relative).read_bytes()
            snapshot_file = snapshot / "files" / relative
            object_file = store / entry["sha256"][:2] / entry["sha256"]
            self.assertTrue(snapshot_file.is_file())
            self.assertTrue(object_file.is_file())
            self.assertTrue(os.path.samefile(snapshot_file, object_file), relative)
            self.assertGreaterEqual(object_file.stat().st_nlink, 2)
            self.assertEqual(snapshot_file.read_bytes(), content)
            self.assertEqual(object_file.read_bytes(), content)
        # Identical content from two source paths shares one object and inode.
        self.assertTrue(
            os.path.samefile(
                snapshot / "files" / "data" / "one.csv",
                snapshot / "files" / "data" / "duplicate.csv",
            )
        )

        verify_pack(snapshot)
        pack_json_text = (snapshot / "pack.json").read_text(encoding="utf-8")
        pack_json = json.loads(pack_json_text)
        self.assertEqual(pack_json["dedup"], dedup)
        self.assertEqual(pack_json["files"], manifest["files"])
        self.assertEqual(set(pack_json), OLD_MANIFEST_KEYS | {"dedup"})
        # No absolute local paths in the manifest.
        self.assertNotIn(str(project), pack_json_text)
        self.assertNotIn(str(store), pack_json_text)
        self.assertNotIn(str(self.root), pack_json_text)
        self.assertEqual(json.loads(json.dumps(dedup)), dedup)

    def test_repeated_packs_reuse_objects_and_keep_old_snapshots_stable(self):
        old_readme = b"old readme\n"
        data = b"x\n1\n"
        round_note = b"round\n"
        project = write_project(
            self.root,
            {
                "README.md": old_readme,
                "data.csv": data,
                "notes/round-01.md": round_note,
            },
        )
        store = self.root / "store"
        snapshot1 = self.root / "snapshot-1"
        manifest1 = pack_project(project, snapshot1, object_store=store)
        self.assertEqual(manifest1["dedup"]["objects_new"], 3)
        self.assertEqual(manifest1["dedup"]["objects_reused"], 0)
        self.assertEqual(len(store_file_relatives(store)), 3)
        old_pack_json = (snapshot1 / "pack.json").read_bytes()
        old_readme_bytes = (snapshot1 / "files" / "README.md").read_bytes()
        self.assertEqual(old_readme_bytes, old_readme)
        old_readme_object = store_object_path(store, old_readme)
        self.assertTrue(old_readme_object.is_file())

        # A fresh snapshot of unchanged files reuses every object and adds none.
        snapshot2 = self.root / "snapshot-2"
        manifest2 = pack_project(project, snapshot2, object_store=store)
        dedup2 = manifest2["dedup"]
        self.assertEqual(dedup2["objects_new"], 0)
        self.assertEqual(dedup2["objects_reused"], 3)
        self.assertEqual(dedup2["unique_objects"], 3)
        self.assertEqual(dedup2["files_linked"], 3)
        self.assertEqual(dedup2["files_copied"], 0)
        self.assertIs(dedup2["fallback"], False)
        self.assertEqual(store_file_relatives(store), sorted(
            f"{sha256(content)[:2]}/{sha256(content)}"
            for content in (old_readme, data, round_note)
        ))
        for entry in manifest2["files"]:
            relative = entry["path"]
            self.assertTrue(
                os.path.samefile(
                    snapshot1 / "files" / relative,
                    snapshot2 / "files" / relative,
                )
            )
            self.assertTrue(
                os.path.samefile(
                    snapshot2 / "files" / relative,
                    store / entry["sha256"][:2] / entry["sha256"],
                )
            )

        # Editing the source later must not touch either old snapshot or its
        # object; the next snapshot gets a new object and reuses the rest.
        new_readme = b"new readme content that is longer\n"
        (project / "README.md").write_bytes(new_readme)
        snapshot3 = self.root / "snapshot-3"
        manifest3 = pack_project(project, snapshot3, object_store=store)
        dedup3 = manifest3["dedup"]
        self.assertEqual(dedup3["objects_new"], 1)
        self.assertEqual(dedup3["objects_reused"], 2)
        self.assertEqual(dedup3["unique_objects"], 3)
        self.assertEqual(dedup3["files_linked"], 3)
        self.assertEqual(dedup3["files_copied"], 0)

        new_readme_object = store_object_path(store, new_readme)
        self.assertTrue(new_readme_object.is_file())
        self.assertNotEqual(old_readme_object, new_readme_object)
        self.assertEqual(old_readme_object.read_bytes(), old_readme)
        self.assertEqual(new_readme_object.read_bytes(), new_readme)
        self.assertEqual(len(store_file_relatives(store)), 4)
        self.assertEqual((snapshot1 / "files" / "README.md").read_bytes(), old_readme)
        self.assertEqual((snapshot2 / "files" / "README.md").read_bytes(), old_readme)
        self.assertEqual((snapshot3 / "files" / "README.md").read_bytes(), new_readme)
        self.assertTrue(
            os.path.samefile(
                snapshot1 / "files" / "README.md", old_readme_object
            )
        )
        self.assertTrue(
            os.path.samefile(
                snapshot3 / "files" / "README.md", new_readme_object
            )
        )
        self.assertFalse(
            os.path.samefile(
                snapshot1 / "files" / "README.md",
                snapshot3 / "files" / "README.md",
            )
        )
        # Unchanged files are still shared with the old snapshots.
        self.assertTrue(
            os.path.samefile(
                snapshot1 / "files" / "data.csv",
                snapshot3 / "files" / "data.csv",
            )
        )
        self.assertEqual((snapshot1 / "pack.json").read_bytes(), old_pack_json)
        verify_pack(snapshot1)
        verify_pack(snapshot2)
        verify_pack(snapshot3)

        # Once more with the edited source: everything is reused.
        snapshot4 = self.root / "snapshot-4"
        manifest4 = pack_project(project, snapshot4, object_store=store)
        dedup4 = manifest4["dedup"]
        self.assertEqual(dedup4["objects_new"], 0)
        self.assertEqual(dedup4["objects_reused"], 3)
        self.assertEqual(dedup4["files_linked"], 3)
        self.assertEqual(len(store_file_relatives(store)), 4)
        verify_pack(snapshot4)

    def test_corrupt_or_partial_existing_object_raises_and_is_never_served(self):
        cases = (
            ("same-size", b"omega\n", b"alpha\n"),
            ("truncated", b"x", b"alpha\n"),
        )
        for label, corrupt, good in cases:
            with self.subTest(label):
                case_root = self.root / label
                project = write_project(
                    case_root, {"a.txt": good, "b.txt": b"bravo\n"}
                )
                store = case_root / "store"
                digest = sha256(good)
                object_path = store / digest[:2] / digest
                object_path.parent.mkdir(parents=True)
                object_path.write_bytes(corrupt)
                snapshot = case_root / "snapshot"

                with self.assertRaises(PackError) as caught:
                    pack_project(project, snapshot, object_store=store)
                self.assertIn("corrupt", str(caught.exception))
                self.assertFalse(snapshot.exists())
                # The bad object is not served, not overwritten and not joined
                # by a partial temp file or a snapshot file.
                self.assertEqual(
                    store_file_relatives(store), [f"{digest[:2]}/{digest}"]
                )
                self.assertEqual(object_path.read_bytes(), corrupt)
                self.assertFalse(
                    any(path.suffix == ".tmp" for path in store.rglob("*"))
                )
                self.assertEqual(
                    sorted(p.name for p in case_root.iterdir()),
                    ["project", "store"],
                )

    def test_copy_fallback_when_hardlink_is_unavailable(self):
        readme = b"Research notes\n"
        csv_data = b"x,y\n1,2\n"
        project = write_project(
            self.root, {"README.md": readme, "data/one.csv": csv_data}
        )
        store = self.root / "store"
        snapshot = self.root / "snapshot-fallback"
        failure = OSError(1, "operation not permitted")
        with mock.patch("roundweft.pack.os.link", side_effect=failure):
            manifest = pack_project(project, snapshot, object_store=store)

        dedup = manifest["dedup"]
        self.assertIs(dedup["enabled"], True)
        self.assertEqual(dedup["objects_new"], 2)
        self.assertEqual(dedup["objects_reused"], 0)
        self.assertEqual(dedup["unique_objects"], 2)
        self.assertEqual(dedup["files_linked"], 0)
        self.assertEqual(dedup["files_copied"], 2)
        self.assertIs(dedup["fallback"], True)
        self.assertTrue(
            dedup["fallback_reason"].endswith("operation not permitted")
        )
        self.assertIn(":", dedup["fallback_reason"])
        self.assertEqual(len(manifest["warnings"]), 2)
        for warning, relative in zip(
            manifest["warnings"], ("README.md", "data/one.csv")
        ):
            self.assertIn("hardlink unavailable", warning)
            self.assertIn(relative, warning)
            self.assertIn("operation not permitted", warning)
        self.assertEqual(
            json.loads((snapshot / "pack.json").read_text(encoding="utf-8"))["dedup"],
            dedup,
        )

        for entry in manifest["files"]:
            relative = entry["path"]
            snapshot_file = snapshot / "files" / relative
            object_file = store / entry["sha256"][:2] / entry["sha256"]
            self.assertEqual(snapshot_file.read_bytes(), (project / relative).read_bytes())
            self.assertTrue(object_file.is_file())
            self.assertFalse(os.path.samefile(snapshot_file, object_file))
        self.assertEqual(len(store_file_relatives(store)), 2)
        verify_pack(snapshot)

        # With hardlinks available again, the same store is reused and linked.
        linked_snapshot = self.root / "snapshot-linked"
        second = pack_project(project, linked_snapshot, object_store=store)
        second_dedup = second["dedup"]
        self.assertEqual(second_dedup["objects_new"], 0)
        self.assertEqual(second_dedup["objects_reused"], 2)
        self.assertEqual(second_dedup["files_linked"], 2)
        self.assertEqual(second_dedup["files_copied"], 0)
        self.assertIs(second_dedup["fallback"], False)
        self.assertIsNone(second_dedup["fallback_reason"])
        self.assertEqual(second["warnings"], [])
        for entry in second["files"]:
            self.assertTrue(
                os.path.samefile(
                    linked_snapshot / "files" / entry["path"],
                    store / entry["sha256"][:2] / entry["sha256"],
                )
            )
        verify_pack(linked_snapshot)

    def test_store_and_output_overlap_and_inside_project_rules(self):
        readme = b"Research notes\n"
        project = write_project(self.root, {"README.md": readme})

        # Output inside the store.
        store = self.root / "store"
        with self.assertRaises(PackError) as caught:
            pack_project(project, store / "snapshot", object_store=store)
        self.assertIn("overlap", str(caught.exception))
        self.assertFalse(store.exists())

        # Store inside the output.
        bundle = self.root / "bundle"
        with self.assertRaises(PackError) as caught:
            pack_project(project, bundle, object_store=bundle / "objects")
        self.assertIn("overlap", str(caught.exception))
        self.assertFalse(bundle.exists())

        # Output and store are the same path.
        same = self.root / "same"
        with self.assertRaises(PackError) as caught:
            pack_project(project, same, object_store=same)
        self.assertIn("overlap", str(caught.exception))
        self.assertFalse(same.exists())

        # The store cannot be the project root itself.
        with self.assertRaises(PackError) as caught:
            pack_project(project, self.root / "bundle-root", object_store=project)
        self.assertIn("project root", str(caught.exception))

        # A store inside the project root must be excluded from the snapshot.
        unexcluded = project / "objects"
        with self.assertRaises(PackError) as caught:
            pack_project(project, self.root / "bundle-nested", object_store=unexcluded)
        self.assertIn("excluded", str(caught.exception))
        self.assertFalse(unexcluded.exists())
        self.assertFalse((self.root / "bundle-nested").exists())

        # The default .roundweft exclusion covers an in-project store, and the
        # store itself never appears in a snapshot or in the object set.
        state_store = project / ".roundweft" / "objects"
        state_bundle = self.root / "bundle-state"
        manifest = pack_project(project, state_bundle, object_store=state_store)
        dedup = manifest["dedup"]
        self.assertIs(dedup["store_inside_project"], True)
        self.assertEqual(dedup["store_relative"], ".roundweft/objects")
        self.assertEqual([entry["path"] for entry in manifest["files"]], ["README.md"])
        self.assertFalse(
            any(entry["path"].startswith(".roundweft/") for entry in manifest["files"])
        )
        self.assertEqual(
            store_file_relatives(state_store), [f"{sha256(readme)[:2]}/{sha256(readme)}"]
        )
        verify_pack(state_bundle)

        reuse_bundle = self.root / "bundle-state-2"
        reuse = pack_project(project, reuse_bundle, object_store=state_store)
        self.assertEqual(reuse["dedup"]["objects_new"], 0)
        self.assertEqual(reuse["dedup"]["objects_reused"], 1)
        self.assertEqual(reuse["dedup"]["store_relative"], ".roundweft/objects")
        self.assertEqual([entry["path"] for entry in reuse["files"]], ["README.md"])
        verify_pack(reuse_bundle)

        # A custom state directory inside the project works when excluded.
        custom_root = self.root / "custom"
        custom_project = write_project(custom_root, {"README.md": readme})
        custom_store = custom_project / "monitor-state" / "objects"
        custom_bundle = custom_root / "bundle"
        custom_manifest = pack_project(
            custom_project,
            custom_bundle,
            exclude=("monitor-state/**",),
            object_store=custom_store,
        )
        self.assertEqual(
            custom_manifest["dedup"]["store_relative"], "monitor-state/objects"
        )
        self.assertEqual(
            [entry["path"] for entry in custom_manifest["files"]], ["README.md"]
        )
        verify_pack(custom_bundle)

        # Existing output safety rules are preserved in dedup mode.
        occupied = self.root / "occupied"
        occupied.mkdir()
        (occupied / "old.txt").write_text("keep me", encoding="utf-8")
        fresh_store = self.root / "fresh-store"
        with self.assertRaises(PackError):
            pack_project(project, occupied, object_store=fresh_store)
        self.assertEqual((occupied / "old.txt").read_text(encoding="utf-8"), "keep me")
        self.assertFalse(fresh_store.exists())
        with self.assertRaises(PackError):
            pack_project(project, project / "bundle", object_store=fresh_store)
        self.assertFalse((project / "bundle").exists())

        # Other invalid store locations are rejected clearly.
        not_a_store = self.root / "not-a-store"
        not_a_store.write_text("file\n", encoding="utf-8")
        with self.assertRaises(PackError) as caught:
            pack_project(project, self.root / "bundle-file-store", object_store=not_a_store)
        self.assertIn("not a directory", str(caught.exception))
        with self.assertRaises(PackError) as caught:
            pack_project(project, self.root / "bundle-empty-store", object_store="")
        self.assertIn("must not be empty", str(caught.exception))

    def test_manifest_only_with_object_store_is_side_effect_free(self):
        project = write_project(self.root, {"README.md": b"Research notes\n"})
        store = self.root / "store"
        snapshot = self.root / "manifest-only"
        manifest = pack_project(
            project, snapshot, manifest_only=True, object_store=store
        )
        dedup = manifest["dedup"]
        self.assertIs(dedup["enabled"], True)
        self.assertIs(dedup["store_inside_project"], False)
        self.assertIsNone(dedup["store_relative"])
        self.assertEqual(dedup["objects_new"], 0)
        self.assertEqual(dedup["objects_reused"], 0)
        self.assertEqual(dedup["unique_objects"], 0)
        self.assertEqual(dedup["files_linked"], 0)
        self.assertEqual(dedup["files_copied"], 0)
        self.assertIs(dedup["fallback"], False)
        self.assertIsNone(dedup["fallback_reason"])
        self.assertIs(manifest["contents_copied"], False)
        self.assertFalse((snapshot / "files").exists())
        self.assertFalse(store.exists())
        self.assertEqual(
            json.loads((snapshot / "pack.json").read_text(encoding="utf-8"))["dedup"],
            dedup,
        )
        verify_pack(snapshot, require_files=False)
        with self.assertRaises(PackError):
            verify_pack(snapshot, require_files=True)
        # Overlap is still refused in manifest-only mode.
        with self.assertRaises(PackError):
            pack_project(
                project,
                store / "nested",
                manifest_only=True,
                object_store=store,
            )
        self.assertFalse(store.exists())

    def test_sensitive_excluded_files_never_become_objects(self):
        readme = b"Research notes\n"
        csv_data = b"x,y\n1,2\n"
        env_secret = b"TOKEN=super-secret\n"
        yaml_secret = b"token: super-secret\n"
        project = write_project(
            self.root,
            {
                "README.md": readme,
                "data.csv": csv_data,
                ".env": env_secret,
                "sub/.env": env_secret,
                "secrets.yaml": yaml_secret,
                "node_modules/pkg/index.js": b"module.exports = 1\n",
            },
        )
        store = self.root / "store"
        snapshot = self.root / "snapshot"
        manifest = pack_project(project, snapshot, object_store=store)
        self.assertEqual(
            [entry["path"] for entry in manifest["files"]], ["README.md", "data.csv"]
        )
        dc = manifest["dedup"]
        self.assertEqual(dc["objects_new"], 2)
        self.assertEqual(dc["unique_objects"], 2)
        self.assertEqual(dc["files_linked"], 2)
        expected_objects = sorted(
            f"{sha256(content)[:2]}/{sha256(content)}"
            for content in (readme, csv_data)
        )
        self.assertEqual(store_file_relatives(store), expected_objects)
        for secret in (env_secret, yaml_secret, b"module.exports = 1\n"):
            secret_object = (
                store / sha256(secret)[:2] / sha256(secret)
            ).relative_to(store).as_posix()
            self.assertNotIn(secret_object, expected_objects)
        self.assertFalse((snapshot / "files" / ".env").exists())
        self.assertFalse((snapshot / "files" / "node_modules").exists())
        verify_pack(snapshot)

        # A scan agrees about which files are included and which sensitive
        # files were protected; requests that only select secrets yield none.
        scan = scan_scope(project)
        self.assertEqual(scan["included_files"], ["README.md", "data.csv"])
        self.assertEqual(
            scan["excluded_sensitive"],
            sorted([".env", "sub/.env", "secrets.yaml", "node_modules/pkg/index.js"]),
        )
        secret_only = self.root / "secret-only"
        secret_manifest = pack_project(
            project, secret_only, include=(".env",), object_store=store
        )
        self.assertEqual(secret_manifest["files"], [])
        sd = secret_manifest["dedup"]
        self.assertEqual(sd["objects_new"], 0)
        self.assertEqual(sd["objects_reused"], 0)
        self.assertEqual(sd["unique_objects"], 0)
        self.assertEqual(sd["files_linked"], 0)
        self.assertEqual(sd["files_copied"], 0)
        self.assertIs(sd["fallback"], False)
        self.assertEqual(store_file_relatives(store), expected_objects)
        self.assertFalse((secret_only / "files").exists())
        verify_pack(secret_only)

    def test_without_object_store_manifest_shape_is_unchanged(self):
        project = write_project(
            self.root,
            {"README.md": b"Research notes\n", "notes/round-01.md": b"Round one\n"},
        )
        snapshot = self.root / "plain-snapshot"
        manifest = pack_project(project, snapshot)
        self.assertEqual(set(manifest), OLD_MANIFEST_KEYS)
        self.assertNotIn("dedup", manifest)
        self.assertEqual(
            set(json.loads((snapshot / "pack.json").read_text(encoding="utf-8"))),
            OLD_MANIFEST_KEYS,
        )
        verified = verify_pack(snapshot)
        self.assertNotIn("dedup", verified)
        self.assertEqual(
            [entry["path"] for entry in manifest["files"]],
            ["README.md", "notes/round-01.md"],
        )
        self.assertFalse(os.path.samefile(
            snapshot / "files" / "README.md",
            project / "README.md",
        ))

        # Positional callers predating object_store keep working.
        positional = self.root / "positional-snapshot"
        positional_manifest = pack_project(
            project, positional, (), ("*.md",), False, "case-pos"
        )
        self.assertEqual(positional_manifest["case_id"], "case-pos")
        self.assertEqual(positional_manifest["files"], [])
        self.assertNotIn("dedup", positional_manifest)


if __name__ == "__main__":
    unittest.main()
