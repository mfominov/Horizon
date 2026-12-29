"""Offline checks for local image selection and build/publish boundaries."""

import importlib.util
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "local_images", Path(__file__).resolve().parents[1] / "scripts/local_images.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class ImageCommandsTest(unittest.TestCase):
    def setUp(self):
        self.config = {
            "namespace": "example",
            "source": "https://github.com/example/project",
            "publish_platforms": "linux/amd64,linux/arm64",
            "default_images": ["api", "worker"],
            "images": {
                "api": {
                    "repository": "api",
                    "dockerfile": "Dockerfile",
                    "context": ".",
                },
                "worker": {
                    "repository": "worker",
                    "dockerfile": "Dockerfile.worker",
                    "context": ".",
                },
            },
        }
        self.git = patch.object(MODULE, "git", return_value="abc123")
        self.git.start()
        self.addCleanup(self.git.stop)

    def test_build_loads_one_platform_without_publishing(self):
        _, commands = MODULE.plan(
            self.config, "build", {"IMAGE_PLATFORM": "linux/arm64"}
        )
        self.assertEqual(len(commands), 2)
        self.assertIn("--load", commands[0])
        self.assertNotIn("--push", commands[0])
        self.assertEqual(
            commands[0][commands[0].index("--platform") + 1], "linux/arm64"
        )

    def test_push_preserves_multiarch_and_attestations(self):
        _, commands = MODULE.plan(
            self.config, "push", {"IMAGES": "worker", "IMAGE_TAG": "v1.2.3"}
        )
        command = commands[0]
        self.assertIn("--push", command)
        self.assertNotIn("--load", command)
        self.assertIn("linux/amd64,linux/arm64", command)
        self.assertIn("ghcr.io/example/worker:v1.2.3", command)
        self.assertIn("--sbom=true", command)

    def test_registry_and_repository_override(self):
        _, commands = MODULE.plan(
            self.config,
            "push",
            {
                "IMAGES": "api",
                "IMAGE_REPOSITORY": "localhost:5000/custom/api",
                "IMAGE_TAG": "test",
            },
        )
        self.assertIn("localhost:5000/custom/api:test", commands[0])

    def test_no_shell_interpretation(self):
        _, commands = MODULE.plan(
            self.config,
            "build",
            {
                "IMAGES": "api",
                "IMAGE_REPOSITORY": "$(touch /tmp/not-executed)",
            },
        )
        self.assertIn("$(touch /tmp/not-executed):sha-abc123", commands[0])

    def test_unknown_and_duplicate_selection_fail(self):
        for selected in ("absent", "api api"):
            with self.subTest(selected=selected), self.assertRaises(ValueError):
                MODULE.plan(self.config, "push", {"IMAGES": selected})

    def test_repository_override_cannot_collide_across_images(self):
        with self.assertRaises(ValueError):
            MODULE.plan(self.config, "push", {"IMAGE_REPOSITORY": "example/shared"})

    def test_multi_platform_load_fails(self):
        with self.assertRaises(ValueError):
            MODULE.plan(
                self.config, "build", {"IMAGE_PLATFORM": "linux/amd64,linux/arm64"}
            )

    def test_invalid_tag_fails(self):
        with self.assertRaises(ValueError):
            MODULE.plan(self.config, "push", {"IMAGE_TAG": "bad tag"})

    def test_manifest_covers_repository_dockerfiles(self):
        root = Path(__file__).resolve().parents[1]
        manifest = json.loads((root / "image-build.json").read_text())
        tracked = subprocess.check_output(
            ["git", "ls-files"], cwd=root, text=True
        ).splitlines()
        expected = {
            path
            for path in tracked
            if "Dockerfile" in Path(path).name
            and not path.startswith(
                (".cursor/", "references/", "tests/", "fixtures/", "docs/poc/")
            )
        }
        self.assertEqual(
            expected, {image["dockerfile"] for image in manifest["images"].values()}
        )
        for image in manifest["images"].values():
            self.assertTrue((root / image["dockerfile"]).is_file())
            self.assertTrue((root / image["context"]).is_dir())


if __name__ == "__main__":
    unittest.main()
