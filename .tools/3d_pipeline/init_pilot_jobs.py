"""Create and preflight repository-configured HOI4 3D model jobs."""

from __future__ import annotations

import argparse
import json
import os
import struct
import sys
from pathlib import Path
from typing import Any, Dict, Optional


def require_meshy_key() -> None:
    """Meshy jobs need the key; a Tripo job (`"provider": "tripo"`) never calls Meshy."""

    if not os.environ.get("MESHY_API_KEY", "").strip():
        print(
            "MESHY_API_KEY is missing or blank. Stop. Run this PowerShell command, "
            "then restart the shell or Codex:\n\n"
            '[Environment]::SetEnvironmentVariable(\n'
            '    "MESHY_API_KEY",\n'
            '    "msy_your_actual_key_here",\n'
            '    "User"\n'
            ")\n"
        )
        raise SystemExit(2)


PIPELINE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PIPELINE_ROOT.parents[1]
sys.path.insert(0, str(PIPELINE_ROOT))

from lib.paths import (  # noqa: E402
    append_history,
    ensure_job_layout,
    file_record,
    read_job_document,
    read_json,
    resolve_job_root,
    utc_now,
    write_json,
)


# The fields of a job entry that `initialize_one` reads directly. The rest come from `unit_type` (profile, kind, actions) and the model settings
# (`prepare_spec`). A Tripo job needs the same ones: its picture is the 3D-ready reference that the review below records.
REQUIRED_ENTRY_FIELDS = (
    "asset_id",
    "runtime_stem",
    "target_height_m",
    "reference_path",
    "reference_source_mode",
    "reference_generator_output",
    "asset_brief",
    "required_components",
    "forbidden_additions",
    "proposed_runtime_identifiers",
)


def missing_entry_fields(spec: Dict[str, Any]) -> list:
    """The required fields (REQUIRED_ENTRY_FIELDS, and `profile` and `asset_kind` for an entry without `unit_type`) a job entry lacks."""

    needed = REQUIRED_ENTRY_FIELDS + (() if spec.get("unit_type") else ("profile", "asset_kind"))
    return [field for field in needed if field not in spec]


def png_dimensions(path: Path) -> Dict[str, int]:
    with path.open("rb") as handle:
        header = handle.read(24)
    if header[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Expected a PNG reference: {path}")
    width, height = struct.unpack(">II", header[16:24])
    return {"width": width, "height": height}


def job_yaml(job: Dict[str, Any]) -> str:
    return json.dumps(job, indent=2, sort_keys=True) + "\n"


# The parent agent's visual judgments about the Meshy reference image. They start
# unanswered (None): a constant True here used to read as an approval nobody gave.
VISUAL_PREFLIGHT_CHECKS = (
    "single_subject",
    "complete_silhouette",
    "component_separation",
    "neutral_background",
    "no_multi_view_board",
    "no_side_profile_sheet",
)


# A reference picture is made from existing references and research, never from nothing: the subject's own reference (the owner's drawing,
# the mod's art) and, for a real-world subject (a tank, a ship, a uniform, a building style), the real references research found
# (photographs, plans, museum pieces, period art) that were given to the image tool. A job lists them in `reference_sources`, one line each
# (a path in the repository, a link, or a book and page). The picture review refuses a job without them, so no paid step starts from a
# picture made from a text prompt alone.
SOURCES_MESSAGE = (
    "The job's reference_sources is empty. A 3D reference picture is made from existing references and research, never from a text "
    "prompt alone. List the subject's own reference (the owner's drawing or the mod's art) and, for a real-world subject, the real "
    "references research found and gave to the image tool, one entry each, in the job entry, then record the review again."
)


def reference_sources(spec: Dict[str, Any]) -> list:
    """The job's `reference_sources`: the non-empty strings of its list (an empty list when it has none)."""

    sources = spec.get("reference_sources") or []
    if isinstance(sources, str):
        sources = [sources]
    return [str(item).strip() for item in sources if isinstance(item, str) and item.strip()]


def pending_visual_preflight(reference_sha256: str) -> Dict[str, Any]:
    return {
        **{check: None for check in VISUAL_PREFLIGHT_CHECKS},
        "approval": None,
        "review": {
            "status": "not_reviewed",
            "reviewer": None,
            "reviewed_at": None,
            "reference_sha256": reference_sha256,
            "notes": None,
        },
    }


def visual_preflight_status(preflight: Dict[str, Any]) -> str:
    """`passed` only for a recorded review that answered every check True and, for a review that records them, named the picture's
    sources (`reference_sources`)."""

    review = preflight.get("review")
    if not isinstance(review, dict) or review.get("status") != "reviewed":
        return "pending_review"
    if "reference_sources" in preflight and not preflight["reference_sources"]:
        return "failed"
    if all(preflight.get(check) is True for check in VISUAL_PREFLIGHT_CHECKS):
        return "passed"
    return "failed"


def recorded_visual_preflight(job_root: Path, reference_sha256: str) -> Optional[Dict[str, Any]]:
    """Return an earlier recorded review of this exact reference image, if any."""

    path = job_root / "refs" / "derived" / "reference_provenance.json"
    if not path.is_file():
        return None
    try:
        preflight = read_json(path).get("visual_preflight")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(preflight, dict):
        return None
    review = preflight.get("review")
    if (
        isinstance(review, dict)
        and review.get("status") == "reviewed"
        and review.get("reference_sha256") == reference_sha256
    ):
        return preflight
    return None


def write_reference_preflight(
    job_root: Path,
    reference_record: Dict[str, Any],
    dimensions: Dict[str, int],
    preflight: Dict[str, Any],
) -> str:
    status = visual_preflight_status(preflight)
    write_json(job_root / "validation" / "reference_preflight.json", {
        "status": status,
        "input_count": 1,
        "input": reference_record,
        "dimensions": dimensions,
        "checks": preflight,
    })
    return status


def record_visual_preflight_review(
    job_root: Path,
    results: Dict[str, Any],
    *,
    reviewer: str,
    notes: str = "",
    sources: Optional[list] = None,
) -> Dict[str, Any]:
    """Record the parent agent's answer to every visual preflight check.

    `sources` is the job entry's current `reference_sources`. When it names any, it replaces the list the job was initialized with, so
    sources added to the entry after the first `init_pilot_jobs.py` run count without initializing the job again (the hobgoblin run,
    2026-11-22, filled the list after the first run and the review refused until the job was initialized a second time)."""

    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("A visual preflight review needs a non-empty reviewer.")
    if set(results) != set(VISUAL_PREFLIGHT_CHECKS) or any(
        not isinstance(results[check], bool) for check in VISUAL_PREFLIGHT_CHECKS
    ):
        raise ValueError(
            "A visual preflight review must answer exactly these checks with true or false: "
            + ", ".join(VISUAL_PREFLIGHT_CHECKS)
        )
    provenance_path = job_root / "refs" / "derived" / "reference_provenance.json"
    if not provenance_path.is_file():
        raise FileNotFoundError(f"Initialize the job before reviewing its reference: {provenance_path}")
    provenance = read_json(provenance_path)
    if sources:
        provenance["reference_sources"] = list(sources)
    sources = provenance.get("reference_sources") or []
    if not sources:
        raise ValueError(SOURCES_MESSAGE)
    recorded = provenance["derived_reference"]
    current = file_record(job_root / recorded["relative_path"], relative_to=job_root)
    if current["sha256"] != recorded["sha256"]:
        raise RuntimeError("The reference image changed since the job was initialized; initialize it again first.")
    preflight = {
        **results,
        "reference_sources": list(sources),
        "approval": "parent_agent_visual_review",
        "review": {
            "status": "reviewed",
            "reviewer": reviewer.strip(),
            "reviewed_at": utc_now(),
            "reference_sha256": current["sha256"],
            "notes": notes or None,
        },
    }
    provenance["visual_preflight"] = preflight
    write_json(provenance_path, provenance)
    status = write_reference_preflight(
        job_root,
        recorded,
        read_json(job_root / "validation" / "reference_preflight.json")["dimensions"],
        preflight,
    )
    append_history(
        job_root,
        state="preflight",
        event="visual_preflight_reviewed",
        actor=reviewer.strip(),
        details={"status": status, "checks": results},
    )
    return {"status": status, "checks": results, "reviewer": reviewer.strip()}


def initialize_one(spec: Dict[str, Any], *, require_review: bool = True) -> Dict[str, Any]:
    """Create or refresh one job.

    While the job is still in preflight, the reference image's visual review must
    be recorded before this returns (`require_review`). The job files are written
    first, so recording the review needs no second initialization.
    """

    slug = spec["asset_id"].rsplit(".", 1)[-1]
    job_root = ensure_job_layout(resolve_job_root(slug))
    reference = job_root / spec["reference_path"]
    if not reference.exists():
        raise FileNotFoundError(
            f"The job's approved 3D-ready picture is missing: {reference}. Put the one picture the model was made from there "
            "(the job's `reference_path`). A new picture is made from references before any paid step (docs/3d-quick-start.md, step 2)."
        )
    original_images = sorted(
        path for path in (job_root / "refs" / "original").iterdir()
        if path.is_file() and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
    )
    if len(original_images) != 1 or original_images[0].name != reference.name:
        raise RuntimeError(
            f"Meshy input gate requires exactly one image in refs/original; found "
            f"{[path.name for path in original_images]}"
        )

    reference_record = file_record(reference, relative_to=job_root)
    dimensions = png_dimensions(reference)
    status = "preflight"
    job_file = job_root / "job.yaml"
    if job_file.exists():
        existing = read_job_document(job_file)
        status = existing.get("status", status)
    job = {
        "schema_version": "1.0.0",
        "job_id": f"hoi4_3d_model_jobs_{slug}",
        "owner_id": "hoi4_3d_model_jobs",
        "asset_id": spec["asset_id"],
        "asset_slug": slug,
        "status": status,
        "provider": spec.get("provider") or "meshy",
        "profile": spec["profile"],
        "asset_kind": spec["asset_kind"],
        "creature_rig_family": spec.get("creature_rig_family"),
        "scale_crosswalk": spec.get("scale_crosswalk"),
        "shared_humanoid_batch": spec.get("shared_humanoid_batch"),
        "shared_humanoid_rig_owner": spec.get("shared_humanoid_rig_owner"),
        "shared_humanoid_role": spec.get("shared_humanoid_role"),
        "image_to_3d_estimate_credits": spec.get("image_to_3d_estimate_credits"),
        "rig_source_target_polycount": spec.get("rig_source_target_polycount"),
        "remesh_estimate_credits": spec.get("remesh_estimate_credits"),
        "rig_estimate_credits": spec.get("rig_estimate_credits"),
        "animation_estimate_credits": spec.get("animation_estimate_credits"),
        "estimated_credits": spec.get("planned_total_credits"),
        "credit_budget": spec.get("credit_budget"),
        "generation": spec.get("generation"),
        "generation_stage": spec.get("generation_stage", "generation"),
        "rig_stage": spec.get("rig_stage"),
        "rig_input_mode": spec.get("rig_input_mode", "input_task_id"),
        "humanoid_rig_route": spec.get("humanoid_rig_route", ""),
        "brief": spec["asset_brief"],
        "required_components": spec["required_components"],
        "forbidden_additions": spec["forbidden_additions"],
        "excluded_provider_objects": spec.get("excluded_provider_objects", []),
        "source": {
            "mode": spec["reference_source_mode"],
            "authorization": "User-authorized agent-generated model reference.",
            "generator_output": spec["reference_generator_output"],
            "reference": reference_record,
            "dimensions": dimensions,
        },
        "meshy_input_gate": {
            "image_count": 1,
            "image": str(reference.relative_to(job_root)).replace("\\", "/"),
            "multi_view_thumbnails": False,
            "side_profile_sheet": False,
            "turnaround_board": False,
        },
        "provider_plan": {
            "ai_model": spec["meshy_ai_model"],
            "resolved_ai_model": spec.get("resolved_meshy_ai_model", spec["meshy_ai_model"]),
            "model_type": "standard",
            "pose_mode": spec["meshy_pose_mode"],
            "topology": "triangle",
            "target_polycount": spec["target_polycount"],
            "enable_pbr": True,
            "should_texture": True,
            "paid_attempts": spec.get("provider_paid_attempts", 1),
            "retry_paid_calls": spec.get("provider_retry_paid_calls", False),
            "estimated_credits": {
                key: value
                for key, value in (
                    ("image_to_3d", spec.get("image_to_3d_estimate_credits")),
                    ("remesh", spec.get("remesh_estimate_credits")),
                    ("rig", spec.get("rig_estimate_credits")),
                    ("animation", spec.get("animation_estimate_credits")),
                )
                if value is not None
            },
        },
        "blender_plan": {
            "provider_height_m": spec["target_height_m"],
            "target_height_m": spec.get("blender_target_height_m", spec["target_height_m"]),
            "effective_runtime_height_m": spec.get("blender_effective_runtime_height_m"),
            "runtime_entity_scale": spec.get("runtime_entity_scale"),
            "max_runtime_footprint_m": spec.get("max_runtime_footprint_m"),
            "runtime_footprint_policy": spec.get("runtime_footprint_policy", "reject"),
            "runtime_diffuse_gamma": spec.get("runtime_diffuse_gamma"),
            "vanilla_scale_reference": spec.get("vanilla_scale_reference"),
            "runtime_stem": spec["runtime_stem"],
            "dependency_lock": ".tools/3d_pipeline/config/dependencies.lock.json",
        },
        "required_actions": spec["required_actions"],
        "runtime": {
            "proposed_identifiers": spec["proposed_runtime_identifiers"],
            "actual_registration": None,
            "live_consumer": None,
            "in_game_evidence": None,
        },
        "handoff": {
            "runtime_handoff": "runtime/handoff.md",
            "crosswalk": "runtime/crosswalk.md",
            "manifest": "manifest.md",
        },
        "created_at": utc_now(),
    }
    # measure_body.py reads these from the job folder: the unit type the body must fit and the anatomy answers (config/body_presets.json).
    for field in ("unit_type", "anatomy", "body_preset", "body_preset_reason"):
        if spec.get(field) is not None:
            job[field] = spec[field]
    if job["provider"] == "tripo":
        # A Tripo job has no Meshy plan: its files come from an inbox (tripo_intake.py) and it is paid in Tripo's app.
        job["input_gate"] = job.pop("meshy_input_gate")
        job["provider_plan"] = {"ai_model": "tripo", "mode": "manual_export", "paid_attempts": 1, "estimated_credits": {}}
    if job_file.exists():
        existing = read_job_document(job_file)
        for field in (
            "created_at",
            "updated_at",
            "selected_provider_task",
            "exports",
            "runtime",
            "provider_lineage",
            "creature_rig_family",
            "scale_crosswalk",
            "shared_humanoid_batch",
            "shared_humanoid_rig_owner",
            "shared_humanoid_role",
            "image_to_3d_estimate_credits",
            "rig_source_target_polycount",
            "remesh_estimate_credits",
            "rig_estimate_credits",
            "animation_estimate_credits",
            "estimated_credits",
            "credit_budget",
            "generation",
            "generation_stage",
            "rig_stage",
            "rig_input_mode",
            "humanoid_rig_route",
            "excluded_provider_objects",
        ):
            if field in existing:
                job[field] = existing[field]
    job_file.write_text(job_yaml(job), encoding="utf-8")

    brief = f"""# {slug}

## Asset brief

{spec["asset_brief"]}

## Profile and output

- Profile: {spec["profile"]}
- Meshy/provider character height: {spec["target_height_m"]} m
- Blender source-mesh calibration height: {spec.get("blender_target_height_m", spec["target_height_m"])} m
- Blender effective runtime height after entity scale: {spec.get("blender_effective_runtime_height_m", spec.get("blender_target_height_m", spec["target_height_m"]))} m
- Unit consumer scale: {spec.get("runtime_entity_scale", "not applicable")}
- Runtime footprint budget: {spec.get("max_runtime_footprint_m", "profile default or not applicable")} m
- Runtime footprint policy: {spec.get("runtime_footprint_policy", "reject")}
- Runtime diffuse gamma grade: {spec.get("runtime_diffuse_gamma", "not applied")}
- Target topology: triangles
- Meshy model: {spec["meshy_ai_model"]}
- Meshy reference: {spec["reference_path"]}
- Meshy input count: exactly one
- Side-profile or multi-view Meshy input: forbidden

## Required components

{chr(10).join(f"- {item}" for item in spec["required_components"])}

## Forbidden additions

{chr(10).join(f"- {item}" for item in spec["forbidden_additions"])}

## Source authorization

The reference was generated by the approved built-in image-generation route for this user-authorized model job. Its source output, dimensions, and checksum are recorded in refs/derived/reference_provenance.json.
"""
    brief_path = job_root / "refs" / "briefs" / "asset_brief.md"
    brief_path.write_text(brief, encoding="utf-8")

    provenance = {
        "schema_version": "1.0.0",
        "asset_id": spec["asset_id"],
        "source_mode": spec["reference_source_mode"],
        "authorization": "User-authorized agent-generated model reference.",
        "generator_output": spec["reference_generator_output"],
        "generation_prompt_record": spec["asset_brief"],
        "derived_reference": reference_record,
        "reference_sources": reference_sources(spec),
        "visual_preflight": recorded_visual_preflight(job_root, reference_record["sha256"])
        or pending_visual_preflight(reference_record["sha256"]),
    }
    write_json(job_root / "refs" / "derived" / "reference_provenance.json", provenance)
    manifest_path = job_root / "refs" / "original" / "input_manifest.json"
    existing_manifest: Dict[str, Any] = {}
    if manifest_path.exists():
        try:
            existing_manifest = read_json(manifest_path)
        except (OSError, json.JSONDecodeError):
            existing_manifest = {}
    existing_manifest.update({
        "image_count": 1,
        "input": reference_record,
        "dimensions": dimensions,
        "sent_to_meshy": False,
    })
    write_json(manifest_path, existing_manifest)
    preflight_status = write_reference_preflight(
        job_root, reference_record, dimensions, provenance["visual_preflight"]
    )
    if not (job_root / "history.jsonl").exists():
        append_history(
            job_root,
            state="preflight",
            event="job_initialized",
            actor="hoi4_3d_model_pipeline",
            details={
                "reference": reference_record,
                "input_image_count": 1,
                "profile": spec["profile"],
            },
        )
    if not (job_root / "manifest.md").exists():
        (job_root / "manifest.md").write_text(
            f"# {slug} model manifest\n\nStatus: preflight\n\n"
            "This manifest is updated only from recorded provider, Blender, "
            "export, reimport, runtime, and in-game evidence.\n",
            encoding="utf-8",
        )
    if require_review and status == "preflight" and preflight_status != "passed":
        raise RuntimeError(
            f"{slug}: the reference image's visual preflight is {preflight_status}. Review the image, then record "
            f"the result with: init_pilot_jobs.py --jobs-config <jobs.json> --record-visual-review {slug} "
            "--reviewer <name> --review-file <answers.json>, where the file answers true or false for each of "
            + ", ".join(VISUAL_PREFLIGHT_CHECKS)
            + ". No paid call has been made."
        )
    return {
        "asset_slug": slug,
        "job_root": str(job_root),
        "reference": reference_record,
        "status": status,
        "visual_preflight": preflight_status,
    }


def initialize_entry(slug: str, spec: Dict[str, Any]) -> Dict[str, Any]:
    """Fill a unit entry the way the runner does, refuse one that lacks a field this step reads, and create the job."""

    if spec.get("unit_type"):
        # A unit-type job gets its profile, kind, actions, model and price estimates the way the runner fills them.
        from run_pilot import prepare_spec

        prepare_spec(spec, require_budget=False)
    absent = missing_entry_fields(spec)
    if absent:
        raise SystemExit(
            f"{slug}: the job entry lacks {', '.join(absent)}. docs/3d-units.md, step 2, has a complete entry to copy. "
            "A Tripo job needs them too: this step records its 3D-ready picture (refs/original) and the review of it."
        )
    # Creating the job is how its reference gets reviewed, so do not demand the review here.
    return initialize_one(spec, require_review=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs-config", required=True, type=Path)
    parser.add_argument("--all", action="store_true")
    parser.add_argument(
        "--record-visual-review",
        metavar="SLUG",
        help="Record the visual preflight review of one initialized job instead of initializing jobs.",
    )
    parser.add_argument("--reviewer", help="Who reviewed the reference image (required with --record-visual-review).")
    parser.add_argument(
        "--review-file",
        type=Path,
        help="JSON file answering each visual preflight check true or false, with an optional 'notes' string.",
    )
    parser.add_argument("jobs", nargs="*")
    args = parser.parse_args()
    config_path = args.jobs_config.resolve()
    try:
        config_path.relative_to(REPO_ROOT)
    except ValueError as exc:
        raise ValueError("--jobs-config must remain inside the repository.") from exc
    payload = read_json(config_path)
    jobs = payload.get("jobs", payload.get("pilots"))
    if not isinstance(jobs, dict) or not jobs:
        raise ValueError("--jobs-config must contain a non-empty jobs mapping.")
    chosen = [args.record_visual_review] if args.record_visual_review else (list(jobs) if args.all or not args.jobs else args.jobs)
    if any(str(jobs.get(name, {}).get("provider") or "meshy").lower() != "tripo" for name in chosen):
        require_meshy_key()
    if args.record_visual_review:
        if args.record_visual_review not in jobs:
            raise KeyError(f"Unknown configured 3D job: {args.record_visual_review}")
        if not args.reviewer or args.review_file is None:
            raise ValueError("--record-visual-review needs --reviewer and --review-file.")
        review_file = args.review_file.resolve()
        try:
            review_file.relative_to(REPO_ROOT)
        except ValueError as exc:
            raise ValueError("--review-file must remain inside the repository.") from exc
        answers = read_json(review_file)
        if not isinstance(answers, dict):
            raise ValueError("--review-file must contain a JSON object.")
        notes = answers.pop("notes", "")
        reviewed_slug = jobs[args.record_visual_review]["asset_id"].rsplit(".", 1)[-1]
        outcome = record_visual_preflight_review(
            resolve_job_root(reviewed_slug), answers, reviewer=args.reviewer, notes=str(notes or ""),
            sources=reference_sources(jobs[args.record_visual_review]),
        )
        print(json.dumps(outcome, indent=2))
        return 0 if outcome["status"] == "passed" else 1
    slugs = list(jobs) if args.all or not args.jobs else args.jobs
    missing = sorted(set(slugs) - set(jobs))
    if missing:
        raise KeyError(f"Unknown configured 3D jobs: {missing}")
    print(json.dumps([initialize_entry(slug, jobs[slug]) for slug in slugs], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
