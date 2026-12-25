# Reusable HOI4 3D model pipeline

For existing GLBs use [one command per military unit](../../docs/3d-military-units.md). For new models see [3D units with Tripo and Blender](../../docs/3d-units.md). This page is the technical reference.

The local commands can use HOI4 Blender Tools directly. Set `HOI4_BLENDER_TOOLS` to an extracted checkout containing `hoi4_blender_tools/worker.py`. The setting reaches the Python and headless Blender processes. The kit also detects the installed Python package and, from Blender, the extension. An invalid explicit setting stops the run. With no add-on the standalone Python reader and writer remain available for infantry and riders. The existing bootstrap still supplies the compatibility exporter described below.

This package provides the bounded source-to-handoff route for custom HOI4
models. It is dormant until a 3D task is accepted and the bootstrap is run.
Runtime caches, provider outputs, reports, job registries, and vendored
dependencies are generated on demand and are not starter files.

## Security and bootstrap gate

The Tripo route, the default for every new unit, needs no key: the agent calls
Tripo Studio MCP, Tripo's own hosted server, under the user's own sign-in, or
Tripo runs in its web app. The kit itself calls no Tripo API unless the user
chooses the API route. Only an
Meshy job (a job without `"provider": "tripo"`) needs a non-blank
`MESHY_API_KEY` before provider preparation, balance checks, or provider calls;
the exact command that sets it is in the [3D agent's hard start gate](../../.claude/agents/hoi4-3d-model-pipeline.md).
The account must be on a paid Meshy plan: on the free plan every task create
returns HTTP 402 and charges nothing, so the free monthly credits shown by the
balance cannot be spent through the API.
An explicitly requested existing non-firearm Blender-only repair may inspect its
approved job, source, dependency lock, adapter schema, bridge, and export stack
without any key and must not invoke a provider. Without a Meshy key (or with
`--without-meshy`) the bootstrap prepares only the Blender stage, which is all a
Tripo job needs; set the key and run it again only for Meshy jobs. Let HOI4 Mod
Setup invoke:

```powershell
python .tools/3d_pipeline/bootstrap_3d_workflow.py `
  --project-root <repository-root> `
  --trusted-launcher <installed-hoi4-mod-setup-executable>
```

Every run installs, for the current user and without administrator rights, only pinned inputs that it checks
against `config/dependencies.lock.json`: Blender 5.2.3 from download.blender.org when no supported Blender is
installed (`compatibility.blender.portable`, exact size and SHA-256 per platform), uv 0.13.10 from its GitHub release
(`compatibility.uv`), and io_pdx_mesh 0.91. The adapter's Python dependencies come from the committed
`adapter/uv.lock` through `uv sync --locked`, and the wrappers start it with `uv run --locked`. The adapter requires the
`mcp` 1.x SDK, because its `FastMCP` server API does not exist in `mcp` 2.x. The host tools' packages (numpy, Pillow,
SciPy) are pinned with hashes in `requirements.lock`. The bootstrap writes what it resolved on this machine to the
git-ignored `config/dependencies.resolved.json` and `config/runtime.json`. It never rewrites the committed lock, so an
installed kit stays unmodified. `doctor.py` checks every requirement and prints the fix for each failure
(the modder guide is `docs/3d-setup.md`).

The bootstrap runs on Windows (x64 and Arm), macOS (Apple Silicon) and Linux (x64). The adapter wrapper is
`wrappers/run_blender_hoi4_adapter.cmd` on Windows and `wrappers/run_blender_hoi4_adapter.sh` elsewhere.
With a Meshy key the bootstrap also verifies the pinned Meshy MCP 0.6.9 package (npm integrity
`sha512-iw9gPAtvxkSx39emL0AN7q9Hqgjjq457s7fDeuFf6GTXd5lLh71LzuayvWfC9+28i18/F5zbGXCiY8qdFX6daw==`,
upstream head `f7fe59e0df5050d8ccf70d118ec084f39a725638`) and its complete
3,950-file runtime tree (SHA-256 `25ee1fcbe68f931c1786725a252dff4b5e06a0f464c6ac13ffb0e31bb88506cd`). The tree leaves out only what npm itself writes at the top of `node_modules` (`.package-lock.json` and the `.bin` command shims), which differs between npm versions. `scripts/refresh_meshy_runtime_pin.py` recomputes the values after a lock change.
`--with-blender-lab` also installs the unrestricted Blender Lab MCP at source commit
`dbbf836ad4b1025f14a2b3b504c43903f39e0b04`, enables its Blender add-on and probes its loopback bridge. It is a
development aid for kit maintainers, and the Tripo route never needs it.

Blender is pinned to the minors in the lock's `compatibility.blender.supported_minors`
(5.1 and 5.2). The bootstrap selects the highest supported minor and refuses any
other, including a `BLENDER_EXE` that names an unsupported build. Every supported
minor installs the same deterministic io_pdx_mesh compatibility archive, derived
from the checksum-locked upstream 0.91 bytes. The derived archive fixes the
removed Python `imp` imports, guards the removed `Material.shadow_method`, and
uses `bpy.context.temp_override` for object joining. The bootstrap verifies the
derived archive digest and each installed patched file on every minor; it
preserves the upstream archive unchanged. A Blender 5.1 `io_pdx_mesh` whose
patched files do not match the lock is replaced.

Credential routes, the one REST exception (the bootstrap's own bounded balance
request that verifies the key) and the rest of the start gates are in the
[production guide](../../.claude/skills/hoi4-3d-model-pipeline/references/production-guide.md#hard-start-gates).
`meshy_client.py` enforces the reviewed route.

## The Tripo route

Every new unit runs here. The Tripo steps happen in Tripo's web app, in the
user's own browser, by hand from a card or by an agent through Claude in Chrome.
Everything else is on the PC: the preset (`tripo/pick_preset.py`,
`tripo/new_job.py`, `config/tripo_presets.json`), the card (`tripo/make_card.py`),
the intake (`tripo_intake.py`), the Blender stage (`run_pilot.py`), the checks
(`tripo/tripo_checks.py`) and the review (`review_unit.py`). The user's approval gets a still image and short videos of the animations, made on demand by `tripo/clip_videos.py` (`docs/3d-units.md`, step 11). The modder guide
`docs/3d-units.md` walks through each step. Which kinds of model are proven is
written once, in each preset's `proven` text; `tripo/proven_types.py` prints it
and keeps the table in that guide equal to it.

## Waiting for the machine

Blender is the heavy step, so every kit command that starts it calls `lib/heavy_job.py` first. It takes an operating system file lock
(`hoi4-kit-heavy-job.lock` in the temporary folder, freed by itself when its holder ends), waits while the free RAM is under a floor
(`HOI4_KIT_MIN_FREE_RAM_GB`, 4 by default), prints one line for each reason it waits, and gives up after `HOI4_KIT_HEAVY_WAIT_MINUTES`
(360 by default). `--skip-heavy-check` or `HOI4_KIT_SKIP_HEAVY_CHECK=1` skips it, and a kit command started by a holder does not wait for it
(`HOI4_KIT_HEAVY_JOB_HELD`). The callers are the bootstrap, `tripo_intake.py`, the adapter calls of `blender_client.py` (so `run_pilot.py`),
`review_unit.py`, `repair_unit.py`, `check_holes.py`, `fit_prop.py` and four `tripo/` sheet and model tools. A Blender command typed by hand goes
through `py -3.13 -B .tools/3d_pipeline/lib/heavy_job.py -- <command>`. `tests/test_heavy_job.py` fails when a tool starts Blender with a bare
`subprocess` call.

## Generation model, credits and recovery (Meshy jobs)

This section and the Meshy tool contract below describe the optional Meshy
provider. A Tripo job's credits are the preset's cap and the price on each Tripo
button (`docs/3d-units.md`, "What a unit costs").

The Meshy generation model is the profile's `generation.ai_model` in
`config/asset_profiles.json` (currently Meshy 7 for every profile); a job may
restate it but never change it. Before paid work, require a live `tools/list`
response whose `meshy_image_to_3d` schema accepts that identifier and compare
it with both `config/meshy_tool_contract.json` and
`config/meshy_tool_schema.lock.json`. The pinned schema was captured from the
published runtime's `tools/list` without authenticated provider calls. Upstream
marks `meshy-7` deprecated in favor of `meshy-7.1`; the profile keeps its model
until the kit changes it. Retired models (`meshy-t1`, `meshy-5`, `meshy-4`,
`meshy-3`), the `lowpoly` model type and the alias `latest` are refused before
any paid call.

Paid work is gated by the job's `credit_budget`, not by a standing
pre-authorization. Prices come from `config/meshy_pricing.json`. Each paid
create checks the remaining budget and the live balance, counts attempts from
`provider/credits/ledger.jsonl` against the contract limits, and reuses an
earlier result before paying (`lib/credits.py`, `lib/reuse.py`). Print the
totals with:

```powershell
python .tools/3d_pipeline/run_pilot.py --credits-report [<job-folder-or-root>]
```

The rules for budgets, attempts, reuse and the ledger are in the
[production guide](../../.claude/skills/hoi4-3d-model-pipeline/references/production-guide.md#credits-and-attempts).

The checked-in package pins the official Meshy runtime bytes. Compatibility
patching, private runtime copying, certificate verification, immediate
pre-spawn rehashing, environment clearing, process-tree ownership, and stale
process cleanup belong to the installed HOI4 Agentic Setup launcher. After any
recovery, run two consecutive schema probes plus a concurrent probe pair, then
one live balance probe through the same app-owned route. A schema mismatch or
surviving exact-route process blocks paid work.

The verified tool family is in `config/meshy_tool_contract.json` (required
tools and the optional Text-to-Motion tools). Use only live-listed tools and
arguments. `meshy_image_to_3d` never gets `multi_view_thumbnails`, and
`meshy_rig` never gets `texture_image_url`. Download each successful GLB
immediately and retain FBX when a rig or action route requires it. The route
each kind of asset takes (firearm units, existing repairs, bipeds, non-bipedal
anatomy) is defined once, in the guide's
[Route selection](../../.claude/skills/hoi4-3d-model-pipeline/references/production-guide.md#route-selection-and-component-completion).

Every project-side stdio call records an exact process-ownership receipt. The
receipt includes the launcher PID, Windows Job Object process IDs, and any
surviving owned PIDs after cleanup; a survivor is a hard failure. Provider
artifact repair and persistence remain app-launcher responsibilities. The
project runner only accepts completed downloads after atomic `.partial`
replacement and checksum recording.

## Job intake and layout

Job registries are feature-owned inputs and are never checked into this starter
directory. Pass an explicit repository-owned registry when initializing or
running jobs:

```powershell
python .tools/3d_pipeline/init_pilot_jobs.py --jobs-config docs/plans/<feature>/3d_jobs.json --all
python .tools/3d_pipeline/run_pilot.py --jobs-config docs/plans/<feature>/3d_jobs.json <asset_slug>
python .tools/3d_pipeline/run_pilot.py --jobs-config docs/plans/<feature>/3d_jobs.json --shared-humanoid-batch <batch_id>
python .tools/3d_pipeline/init_pilot_jobs.py --jobs-config docs/plans/<feature>/3d_jobs.json --record-visual-review <asset_slug> --reviewer <name> --review-file <answers.json>
```

The registry contains a non-empty `jobs` mapping, and each paid job needs a
whole-number `credit_budget`. `run_pilot.py` refuses a paid job without one, and
refuses a job whose reference image has not passed the recorded visual review
(see the guide's
[Exactly one reference image](../../.claude/skills/hoi4-3d-model-pipeline/references/production-guide.md#exactly-one-reference-image-per-meshy-geometry-task)).
Each job resolves to:

```text
docs/assets/<owner_id>/models_3d/<asset_slug>/
  job.yaml
  manifest.md
  history.jsonl
  refs/{original,derived,briefs}/
  provider/{requests,responses,tasks,submissions,credits,downloads,rejected}/
  blender/{source,reference,working,checkpoints,previews,reports}/
  textures/{source,processed,dds}/
  export/{mesh,anim}/
  validation/
  evidence/
  logs/
  runtime/{handoff.md,crosswalk.md}
```

Each geometry task receives exactly one approved image: on a Tripo job the file
the job's `reference_path` names, on a Meshy job the body at
`refs/original/meshy_input.png` and each firearm at
`refs/firearms/<firearm_id>/meshy_input.png`. Multi-view boards, turnaround sheets,
collages, and separate front/rear inputs are forbidden. Provider source files
remain immutable evidence, and all adapter payload paths are job-relative.

## Optional motion and latest repair tools

The client supports Text-to-Motion (`meshy_text_to_motion`, with the generic
`meshy_get_task_status`, `meshy_list_tasks` and `meshy_download_model`),
animation-library discovery (`meshy_list_animations`), and exclusive
preset/generated-motion retarget inputs. These require actual live schema
exposure through the app-owned launcher; the attempt limit is the contract's
`max_text_to_motion_attempts`. No project wrapper/runtime patch or direct REST
fallback was introduced. See the skill's `references/motion-and-repair-qa.md` for source,
attempt, credit, format, measured-root, phase, and interpolation gates.

The adapter adds hash-bound standalone FBX inspection, explicit batch
skin/winding/corner-normal repair, exact vertex remap, rigid assembly yaw,
identity-leaf equivalence repair, and initial animation-root export correction.
Existing-body atlas rebinding can preserve an inspected budget up to 2048;
new components retain their calibrated default. All operations stay job-bounded
and source guarded. Rebootstrap generated target installation locks after
updating adapter sources; old deployment locks must not advertise new code.

Blender transport initializes and drains the matching response before closing
stdin. Mutation calls are not automatically replayed after uncertain transport;
inspect saved request/checkpoint/report receipts before continuing. Read-only
inspection retries remain separate.

## Blender adapter contract

`adapter/hoi4_blender_mcp.py` exposes only `hoi4_blender_*` operations. The
bootstrap derives the generated operation allowlist directly from those
functions, so the module, client, config, and dependency evidence cannot drift
through separate hand-written lists. No tool accepts arbitrary Python, shell,
URL, or unrestricted absolute write paths.

The reusable operations cover dual-source candidate preparation; action-channel,
mesh-region, component, landmark, winding, and material-visibility inspection;
texture processing; explicit skin, vertex, material, mesh-patch, and winding
repair; fitted humanoid and measured-creature rigs/actions; rigid components
and locators; action-phase patching and grounding; static and skeletal material
stream partitioning; accepted-reimport promotion; mesh/animation export;
verified FBX and native BVH import; retiming; guarded export-coordinate
checkpointing; configurable weight transfer/sanitation; runtime sanitization;
reimport proof; and checkpointing.

Rigid weapon attachment copies one explicitly named weapon object from one
checkpoint into another, validates collision policy, optionally creates one
weapon bone, preserves existing bones/actions, parents the object rigidly, and
records transform and edge-length retention evidence. It does not author or
replace animation.

The route may preserve and process a passing `meshy_animate` or approved
professional-source action, or author the required substantive skeletal action
in Blender under the route-selection policy. Blender-authored work must retain
editable bones, weights, keys, phase intent, and deformation/contact evidence.
Static aliases, shared-root transforms, and semantic role reuse are invalid.

Animation import is fail-closed. Its repository-owned provenance receipt must
name a verified source kind, reference ID, source file checksum, exact source
action, exact source armature when supplied, and exact target armature. Action
names may include balanced parenthetical qualifiers and are matched exactly.
Retargeted location channels use `source_world_scale / target_world_scale`;
rest-data ratios are audit evidence, not the coordinate conversion.

Native BVH import additionally verifies the BVH header, filename/action
identity, explicit bone-chain map, axis and scale settings, frame-rate
conversion, root-motion policy, and the saved/reopened curve signature. Before
PDX animation export, the export-coordinate checkpoint fails closed on
protected source/reference changes, topology or material binding drift,
armature/bone drift, action drift, or missing approved provenance.

Preparation persists normalization through a saved-checkpoint reopen. It
verifies applied scale, axes, origin, grounding, and expected dimensions from
the saved file. When a geometry source is available, bounded convergence may
correct a persisted mismatch, but stalls, divergence, sign changes, invalid
measurements, and correction-cap exhaustion all fail closed. Shared humanoid
continuation requires verified receipts for idle, move, attack, and death.
Missing or failed roles follow the bounded Blender recovery policy and never
become static or semantically aliased locomotion.

Dual-source preparation resets the accepted target rig to an action-free base,
requires one explicitly selected geometry mesh, and records the exact source
mesh set. Weight transfer may use four-nearest, bone-distance, automatic, or
nearest-face barycentric modes; sanitation enforces an explicit one-to-four
influence cap. Grounding may exclude vertices dominated by named non-contact
bones so tails, weapons, and similar appendages do not define the floor.

## HOI4 validation rules

- Calibrate humanoids and buildings against the exact installed vanilla mesh
  and entity consumer. Apply entity scale exactly once.
- Repair or reject holes, loose components, non-manifold edges, degenerates,
  missing semantic components, invalid weights, and ungrounded actions. The
  gates fail closed: `candidate_gate` blocks on a missing measurement, the
  texture cap is read from the PNG header, and an uncaptured io_pdx_mesh
  export report is refused. Limits and per-profile `exceptions` are in
  `config/asset_profiles.json` (see the guide's Fail-closed gates). The
  topology checks count position-welded geometry, so UV seams are not holes or
  loose parts, and each profile's `validation_calibration` records the
  measurements behind its limits.
- Preserve provider textures and derive PDX diffuse, packed specular, and
  normal maps deterministically. For `PdxMeshAdvanced`, packed specular alpha
  is glossiness (`255 - roughness`), not raw roughness.
- Use the selected installed shader. Static map-building precedent currently
  uses `PdxMeshAdvancedSnow` and a 4.0 m runtime X/Y ceiling.
- Export with the selected file operations and record which exporter was used. Reopen the
  actual `.mesh` and every `.anim` and retain byte-level evidence.
- Sample loop actions at start, quarter, midpoint, three-quarter, and end.
- Select source exports before runtime synchronization and record source and
  destination hashes. Runtime wiring remains parent-owned.

## Focused validation

The source-only checks do not require provider spend:

```powershell
python -m compileall -q .tools/3d_pipeline
python -m unittest discover -s .tools/3d_pipeline/tests -p "test_*.py"
python .tools/3d_pipeline/verify_environment.py
```

Once the bootstrap has materialized `config/blender_hoi4_adapter.json`, the
verifier starts the adapter through `wrappers/run_blender_hoi4_adapter.cmd`,
completes MCP `initialize` and `tools/list`, and blocks unless the served tools
match the adapter source. Without that config it reports the adapter as
`not_materialized`; add `--probe-adapter` to make that a failure. The probe
makes no provider calls. Add `--probe-meshy` only after bootstrap when a live
authenticated schema and balance probe is intended. Run the Blender integration script through the
lock-selected Blender executable; it creates only temporary `.blend` files.

The model worker owns sources, checkpoints, textures, exports, validation,
provenance, sound-source research, and handoff evidence. The parent owns
`.asset`, entity, `.gfx`, sound definitions, gameplay wiring, active runtime
copies, live consumers, and in-game proof.
