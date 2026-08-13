import json
import tempfile
import unittest
from pathlib import Path

from ci import validate_camera_device_tree_artifacts as validator


REPO_ROOT = Path(__file__).resolve().parents[1]


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def artifact(output: str, *, platforms: list[str] | None = None) -> dict[str, object]:
    stem = Path(output).stem
    return {
        "id": "dsboard-thrmax.vls-gm2.default",
        "type": "camera-overlay",
        "output": output,
        "source": f"overlay/{stem}.dts",
        "makefile": "overlay/Makefile",
        "makeVariable": "dtbo-y",
        "platforms": platforms if platforms is not None else ["dsboard-thrmax"],
        "camera": "vls-gm2",
        "variant": "default",
        "lifecycle": "supported",
    }


def create_fixture(root: Path) -> None:
    output = "tegra264-p4071-camera-dsboard-thrmax-vls-gm2-overlay.dtbo"
    (root / "overlay").mkdir(parents=True)
    (root / "overlay/Makefile").write_text(f"dtbo-y += {output}\n", encoding="utf-8")
    (root / f"overlay/{Path(output).stem}.dts").write_text("/dts-v1/;\n", encoding="utf-8")
    write_json(
        root / validator.INDEX_PATH,
        {
            "schemaVersion": 1,
            "kind": "camera-device-tree-artifact-index",
            "fragments": ["ci/camera-device-tree-artifacts/partners/dsboard-thrmax.json"],
        },
    )
    write_json(
        root / "ci/camera-device-tree-artifacts/partners/dsboard-thrmax.json",
        {
            "schemaVersion": 1,
            "kind": "camera-device-tree-artifact-fragment",
            "group": "partners/dsboard-thrmax",
            "artifacts": [artifact(output)],
        },
    )


class DeviceTreeCatalogTests(unittest.TestCase):
    def test_shared_and_partner_fragment_groups_are_taxonomy_scoped(self) -> None:
        self.assertEqual(
            validator.fragment_group({"platforms": ["dsboard-thrmax"]}),
            "partners/dsboard-thrmax",
        )
        self.assertEqual(validator.fragment_group({"platforms": []}), "shared")

    def test_nvidia_reference_overlays_are_source_only_shared_artifacts(self) -> None:
        fragment = json.loads(
            (REPO_ROOT / "ci/camera-device-tree-artifacts/shared.json").read_text(
                encoding="utf-8"
            )
        )

        self.assertEqual(fragment["group"], "shared")
        self.assertEqual(len(fragment["artifacts"]), 14)
        for artifact in fragment["artifacts"]:
            with self.subTest(artifact=artifact["id"]):
                self.assertEqual(artifact["platforms"], [])
                self.assertEqual(artifact["camera"], "nvidia-reference")
                self.assertEqual(artifact["lifecycle"], "sourceOnly")

    def test_current_branch_makefiles_dts_and_catalog_are_three_way_consistent(self) -> None:
        digest = validator.validate_repository(REPO_ROOT)

        self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_supported_dsboard_overlays_use_overlay_file_names(self) -> None:
        fragment = json.loads(
            (REPO_ROOT / "ci/camera-device-tree-artifacts/partners/dsboard-thrmax.json").read_text(
                encoding="utf-8"
            )
        )
        overlays = fragment["artifacts"]

        self.assertEqual(len(overlays), 5)
        for artifact in overlays:
            with self.subTest(artifact=artifact["id"]):
                self.assertEqual(artifact["platforms"], ["dsboard-thrmax"])
                self.assertEqual(artifact["lifecycle"], "supported")
                self.assertTrue(artifact["source"].endswith("-overlay.dts"))
                self.assertTrue(artifact["output"].endswith("-overlay.dtbo"))
                self.assertTrue((REPO_ROOT / artifact["source"]).is_file())

    def test_new_dsboard_source_without_makefile_or_catalog_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            create_fixture(root)
            source = root / "overlay/tegra264-p4071-camera-dsboard-thrmax-vls-gm2-tunnel-overlay.dts"
            source.write_text("/dts-v1/;\n", encoding="utf-8")

            with self.assertRaisesRegex(validator.CatalogError, "uncatalogued camera source.*dsboard"):
                validator.validate_repository(root)

            pending = validator.scaffold(root)["artifacts"]
            self.assertEqual(pending[0]["id"], "dsboard-thrmax.vls-gm2.tunnel")
            self.assertIsNone(pending[0]["makeVariable"])
            self.assertEqual(pending[0]["lifecycle"], "sourceOnly")

    def test_new_dsboard_makefile_output_without_catalog_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            create_fixture(root)
            output = "tegra264-p4071-camera-dsboard-thrmax-vls-gm2-fsync-overlay.dtbo"
            with (root / "overlay/Makefile").open("a", encoding="utf-8") as handle:
                handle.write(f"dtbo-y += {output}\n")
            (root / f"overlay/{Path(output).stem}.dts").write_text("/dts-v1/;\n", encoding="utf-8")

            with self.assertRaisesRegex(validator.CatalogError, "uncatalogued Makefile camera output"):
                validator.validate_repository(root)

    def test_makefile_output_without_matching_dts_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            create_fixture(root)
            source = next((root / "overlay").glob("*.dts"))
            source.unlink()

            with self.assertRaisesRegex(validator.CatalogError, "has no matching DTS"):
                validator.validate_repository(root)

    def test_filename_platform_token_must_match_catalog_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            create_fixture(root)
            index_path = root / validator.INDEX_PATH
            index = json.loads(index_path.read_text(encoding="utf-8"))
            index["fragments"] = ["ci/camera-device-tree-artifacts/partners/wrong-platform.json"]
            write_json(index_path, index)
            source = root / "ci/camera-device-tree-artifacts/partners/dsboard-thrmax.json"
            fragment = json.loads(source.read_text(encoding="utf-8"))
            fragment["group"] = "partners/wrong-platform"
            fragment["artifacts"][0]["platforms"] = ["wrong-platform"]
            destination = root / "ci/camera-device-tree-artifacts/partners/wrong-platform.json"
            write_json(destination, fragment)
            source.unlink()

            with self.assertRaisesRegex(validator.CatalogError, "implies platform dsboard-thrmax"):
                validator.validate_repository(root)

    def test_catalog_fragment_group_must_match_platform(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            create_fixture(root)
            index_path = root / validator.INDEX_PATH
            index = json.loads(index_path.read_text(encoding="utf-8"))
            index["fragments"] = ["ci/camera-device-tree-artifacts/shared.json"]
            write_json(index_path, index)
            source = root / "ci/camera-device-tree-artifacts/partners/dsboard-thrmax.json"
            fragment = json.loads(source.read_text(encoding="utf-8"))
            fragment["group"] = "shared"
            destination = root / "ci/camera-device-tree-artifacts/shared.json"
            write_json(destination, fragment)
            source.unlink()

            with self.assertRaisesRegex(
                validator.CatalogError, "must be stored in 'partners/dsboard-thrmax'"
            ):
                validator.validate_repository(root)

    def test_fragment_path_must_match_declared_group(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            create_fixture(root)
            index_path = root / validator.INDEX_PATH
            index = json.loads(index_path.read_text(encoding="utf-8"))
            index["fragments"] = ["ci/camera-device-tree-artifacts/partners/misplaced.json"]
            write_json(index_path, index)
            source = root / "ci/camera-device-tree-artifacts/partners/dsboard-thrmax.json"
            destination = root / "ci/camera-device-tree-artifacts/partners/misplaced.json"
            source.replace(destination)

            with self.assertRaisesRegex(validator.CatalogError, "fragment path.*group"):
                validator.validate_repository(root)

    def test_orphan_fragment_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            create_fixture(root)
            write_json(root / "ci/camera-device-tree-artifacts/partners/orphan.json", {})

            with self.assertRaisesRegex(validator.CatalogError, "orphan device-tree catalog"):
                validator.validate_repository(root)

    def test_empty_fragment_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            create_fixture(root)
            fragment_path = root / "ci/camera-device-tree-artifacts/partners/dsboard-thrmax.json"
            fragment = json.loads(fragment_path.read_text(encoding="utf-8"))
            fragment["artifacts"] = []
            write_json(fragment_path, fragment)

            with self.assertRaisesRegex(validator.CatalogError, "artifacts must not be empty"):
                validator.validate_repository(root)

    def test_unknown_schema_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            create_fixture(root)
            index_path = root / validator.INDEX_PATH
            index = json.loads(index_path.read_text(encoding="utf-8"))
            index["schemaVersion"] = 2
            write_json(index_path, index)

            with self.assertRaisesRegex(validator.CatalogError, "unknown.*schemaVersion"):
                validator.validate_repository(root)


if __name__ == "__main__":
    unittest.main()
