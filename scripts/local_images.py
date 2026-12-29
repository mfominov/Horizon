"""Build and publish this repository's images without a hosted CI runner."""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(
        ["git", *args], cwd=ROOT, text=True, stderr=subprocess.PIPE
    ).strip()


def plan(config, operation, env):
    """Return argv arrays; configuration values are never interpreted by a shell."""
    images = config["images"]
    requested = env.get("IMAGES", "").replace(",", " ").split()
    selected = requested or config["default_images"]
    if not selected or len(selected) != len(set(selected)):
        raise ValueError("IMAGES must select one or more distinct images")
    unknown = set(selected) - set(images)
    if unknown:
        raise ValueError("Unknown IMAGES: " + ", ".join(sorted(unknown)))
    if operation == "list":
        return selected, []
    platform = env.get("IMAGE_PLATFORM") or "linux/amd64"
    if operation == "build" and "," in platform:
        raise ValueError(
            "image-build loads one platform; use IMAGE_PLATFORM=linux/arm64 or linux/amd64"
        )
    tag = env.get("IMAGE_TAG") or "sha-" + git("rev-parse", "--short=12", "HEAD")
    if not re.fullmatch(r"[\w][\w.-]{0,127}", tag, flags=re.ASCII):
        raise ValueError("Invalid IMAGE_TAG")
    repository_override = env.get("IMAGE_REPOSITORY", "")
    if repository_override and len(selected) != 1:
        raise ValueError(
            "IMAGE_REPOSITORY requires exactly one image selected with IMAGES"
        )
    commit = git("rev-parse", "HEAD")
    created = git("show", "-s", "--format=%cI", "HEAD")
    registry = (env.get("IMAGE_REGISTRY") or "ghcr.io").rstrip("/")
    namespace = (env.get("IMAGE_NAMESPACE") or config["namespace"]).strip("/")
    commands = []
    for name in selected:
        image = images[name]
        platforms = env.get("IMAGE_PLATFORMS") or image.get(
            "publish_platforms", config["publish_platforms"]
        )
        if image.get("requires") and operation == "push" and "," in platforms:
            raise ValueError(
                f"{name}: a prebuilt binary requires a single IMAGE_PLATFORMS value"
            )
        repository = (
            repository_override or f"{registry}/{namespace}/{image['repository']}"
        )
        command = [
            "docker",
            "buildx",
            "build",
            "--file",
            image["dockerfile"],
            "--platform",
            platform if operation == "build" else platforms,
            "--tag",
            f"{repository}:{tag}",
            "--label",
            f"org.opencontainers.image.source={config['source']}",
            "--label",
            f"org.opencontainers.image.revision={commit}",
            "--label",
            f"org.opencontainers.image.created={created}",
        ]
        values = {
            "GIT_REPO": config["source"],
            "GIT_COMMIT": commit,
            "GIT_DATE": created,
            "BUILD_DATE": created,
        }
        for arg in image.get("identity_args", []):
            command += ["--build-arg", f"{arg}={values[arg]}"]
        for key, value in image.get("build_args", {}).items():
            command += ["--build-arg", f"{key}={value}"]
        if operation == "push":
            command += ["--provenance=mode=max", "--sbom=true", "--push"]
        else:
            command += ["--load"]
        command += [image["context"]]
        commands.append(command)
    return selected, commands


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("build", "push", "list"))
    args = parser.parse_args()
    config = json.loads((ROOT / "image-build.json").read_text())
    selected, commands = plan(config, args.operation, os.environ)
    if args.operation == "list":
        for name, image in config["images"].items():
            marker = "default" if name in config["default_images"] else "explicit"
            print(
                f"{name} [{marker}]: {image['dockerfile']} (context {image['context']})"
            )
        return
    dry_run = os.environ.get("IMAGE_DRY_RUN") == "1"
    # Validate the entire selection before any build or registry write.
    for name in selected:
        image = config["images"][name]
        if not (ROOT / image["dockerfile"]).is_file():
            raise ValueError(f"Dockerfile missing for {name}")
        if not dry_run:
            for path in image.get("requires", []):
                if not (ROOT / path).is_file():
                    raise ValueError(
                        f"{name}: prepare {path} first; see LOCAL_IMAGES.md"
                    )
    for command in commands:
        print(shlex.join(command), flush=True)
        if not dry_run:
            subprocess.run(command, cwd=ROOT, check=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
        print(f"image operation failed: {error}", file=sys.stderr)
        sys.exit(1)
