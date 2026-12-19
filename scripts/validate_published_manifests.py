"""Validate the single published setup manifest."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

import generate_manifest_evidence as generator
from manifest_schema import load_manifest_schema

sys.path.insert(0, str(Path(__file__).resolve().parent))
from live_testing_provider_data import build_live_testing_components
from image_generation_provider_data import build_image_generation_components, build_image_generation_table
from coding_environment_data import (
    REMOVED_COMPONENTS,
    build_coding_environment_components,
    build_coding_environment_table,
)


ROOT = Path(__file__).resolve().parents[1]
REFRESH = ("python scripts/generate_manifest_evidence.py --manifest hoi4-mod-setup.manifest.json --source-root . "
    "--revision <the last commit that changed an installed file>")


def evidence_behind(root: Path, manifest: dict, head: str | None = None) -> list[str]:
    """Installed files whose evidence no longer matches HEAD: the evidence names `generated_for_revision`, so it can be
    exact for that commit while a later commit added, changed or removed a file a component installs. Setup refuses such
    an install, so a release needs this list empty."""
    head = head or subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    if head == manifest["generated_for_revision"]:
        return []
    snapshot = generator.git_snapshot(root, head)
    behind: list[str] = []
    for component in manifest["components"]:
        try:
            current = generator.git_evidence_for(component, snapshot)
        except SystemExit as problem:
            behind.append(f"{component['id']}: {problem}")
            continue
        published = {item["path"]: item.get("sha256") for item in component["expected_files"]}
        now = {item["path"]: item.get("sha256") for item in current}
        for path in sorted(set(published) | set(now)):
            if published.get(path) != now.get(path):
                what = "added" if path not in published else "removed" if path not in now else "changed"
                behind.append(f"{component['id']}: {path} {what}")
    return behind


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Validate the single published setup manifest.")
    parser.add_argument("--release", action="store_true",
        help="also fail when an installed file changed after generated_for_revision (run before a release is pushed)")
    arguments = parser.parse_args(argv)
    manifest = json.loads((ROOT / "hoi4-mod-setup.manifest.json").read_text(encoding="utf-8-sig"))
    schema = load_manifest_schema(manifest.get("schema_version"), ROOT)
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(manifest)
    if not str(manifest.get("schema_version", "")).startswith("7."):
        raise SystemExit("published manifest has the wrong schema major")
    if manifest.get("image_generation") != build_image_generation_table(ROOT):
        raise SystemExit("published image-generation provider table is stale")
    expected_provider_components = {item["id"]: item for item in build_image_generation_components(ROOT)}
    published_provider_components = {
        item["id"]: item for item in manifest["components"] if item["id"].startswith("imagegen.")
    }
    if set(published_provider_components) != set(expected_provider_components):
        raise SystemExit("published image-generation component list is stale")
    for component_id, expected in expected_provider_components.items():
        published = dict(published_provider_components[component_id])
        published.pop("expected_files", None)
        expected.pop("expected_files", None)
        if published != expected:
            raise SystemExit(f"stale image-generation component declaration: {component_id}")
    component_ids = {component["id"] for component in manifest["components"]}
    environment_ids = {environment["id"] for environment in manifest["coding_environments"]}
    provider_ids = {provider["id"] for provider in manifest["image_generation"]["providers"]}
    if manifest["image_generation"]["default_provider"] not in provider_ids:
        raise SystemExit("the default image-generation provider is not declared")
    for provider in manifest["image_generation"]["providers"]:
        route = provider["route"]
        component_id = route.get("component_id")
        if component_id and component_id not in component_ids:
            raise SystemExit(f"undeclared image-generation component for {provider['id']}: {component_id}")
        primary = route.get("requires_primary_coding_environment")
        if primary and primary not in environment_ids:
            raise SystemExit(f"unsupported primary coding environment for {provider['id']}: {primary}")
    if "live_testing" in manifest:
        raise SystemExit("the published manifest must not carry a live-testing provider table")
    for expected in build_live_testing_components(manifest["components"]):
        actual = next(c for c in manifest["components"] if c["id"] == expected["id"])
        expected.pop("expected_files", None)
        actual = dict(actual)
        actual.pop("expected_files", None)
        if actual != expected:
            raise SystemExit("stale live-testing component: " + expected["id"])
    if manifest["coding_environments"] != build_coding_environment_table():
        raise SystemExit("published coding-environment table is stale")
    published = {component["id"]: component for component in manifest["components"]}
    for removed in REMOVED_COMPONENTS:
        if removed in published:
            raise SystemExit(f"retired coding-environment component is still published: {removed}")
    for expected in build_coding_environment_components(manifest["components"]):
        actual = dict(published.get(expected["id"]) or {})
        actual.pop("expected_files", None)
        expected.pop("expected_files", None)
        if actual != expected:
            raise SystemExit("stale coding-environment component: " + expected["id"])
    for definition in manifest["coding_environments"]:
        registration = definition.get("mcp_registration")
        if registration:
            owner = published.get(registration["component_id"])
            if owner is None or owner.get("coding_environment") != definition["id"] or owner["destination"]["path"] != registration["path"]:
                raise SystemExit("coding-environment MCP registration does not match its component: " + definition["id"])
    revision = manifest["generated_for_revision"]
    snapshot = generator.git_snapshot(ROOT, revision)
    for component in manifest["components"]:
        if component["expected_files"] != generator.git_evidence_for(component, snapshot):
            raise SystemExit(f"stale file evidence for component {component['id']}")
    behind = evidence_behind(ROOT, manifest)
    if behind:
        listed = "; ".join(behind[:10]) + (f"; and {len(behind) - 10} more" if len(behind) > 10 else "")
        message = (f"manifest evidence is behind HEAD: {len(behind)} installed file(s) changed after {revision[:12]} "
            f"({listed}). Setup refuses such an install. Refresh it: {REFRESH}")
        if arguments.release:
            raise SystemExit(message)
        print("WARNING " + message)
    print("Published canonical manifest is schema-valid and exact" + (" for its revision." if behind else "."))


if __name__ == "__main__":
    main()
