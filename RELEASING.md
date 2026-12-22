# Releasing Agentic HOI4 Modding

Release from the Claude-first source repository. Keep package code, generated runtime files, MCP pins, schema, and manifest evidence together. Never package machine-local credentials or generated provider outputs.

## Prepare and validate

1. Verify the HOI4 Agent Tools public package pin before choosing the release revision. Read npm's exact `dist.integrity` and refresh a clean published-package tree with `scripts/refresh_mcp_package_pin.py`, using the bootstrap's exact per-platform private npm version. Re-read the bootstrap, manifest, and integration guide; the bootstrap contract tests must agree on the exact version, integrity, entry hash, and package-tree evidence. Verify clean Windows/Linux x64 installs under both supported Node majors; the host's global npm version must not change the result. Do not reuse a local archive's integrity as published npm evidence or bless a different npm realization by changing a tree hash.
2. Include the Apache-2.0 `LICENSE` and `NOTICE`. The maintainer selected the same package license as HOI4 Agentic Setup on 2026-10-11. Third-party wiki and visual material retains separate terms and provenance; the root license does not establish missing third-party permission. Update manifest license/provenance evidence only when supported by actual declarations. Do not infer permission from a public download.
3. Generate runtime projections and run all source checks with Python 3.13:

   ```powershell
   python -m pip install "jsonschema==4.25.1" "Pillow==12.2.0" "openpyxl==3.1.5" "numpy==2.2.6" "scipy==1.15.3" "uv==0.7.8"
   python .tools/sync/generators.py
   python -m unittest discover -s scripts -p "test_*.py"
   python scripts/test_agent_sync_contract.py
   python -m unittest discover -s .claude/skills/hoi4-feature-assets/tools/tests -p "test_*.py"
   python -m unittest discover -s .claude/skills/xlsx/tests -p "test_*.py"
   python -m unittest discover -s .tools/tests -p "test_*.py"
   python -m unittest discover -s .tools/gfx -p "test_*.py"
   python scripts/check_shared_tools.py
   python .tools/check.py full --require-all --only script-rules gfx shelf guidance generators quality
   python .tools/sync/generators.py --check
   python .tools/sync/sync_agents.py --verify
   python .tools/wiki/verify_wiki_snapshot.py
   python -m compileall -q .tools/3d_pipeline
   python -m unittest discover -s .tools/3d_pipeline/tests -p "test_*.py"
   python .tools/3d_pipeline/verify_environment.py
   python scripts/check_release_package.py
   git diff --check
   ```

4. Run the Blender integration script with an installed supported Blender executable: `blender --background --python-exit-code 1 --python .tools/3d_pipeline/tests/blender_rigid_weapon_attachment_integration.py`. This writes temporary fixtures only. If Blender is unavailable, record that limitation; source checks cannot establish Blender runtime behavior. Live Meshy probes (optional, old Meshy jobs only) require credentials and are separate from release unit tests; the Tripo route has no provider API to probe.
5. Commit source changes, then generate the manifest against that exact source commit:

   ```powershell
   $releaseRevision = git rev-parse HEAD
   python scripts/generate_manifest_evidence.py --manifest hoi4-mod-setup.manifest.json --source-root . --revision $releaseRevision
   python scripts/validate_published_manifests.py --release
   git diff --check
   git add -- hoi4-mod-setup.manifest.json
   git commit -m "Refresh release manifest evidence"
   ```

   The manifest commit points to its preceding source commit; it cannot hash itself. `--release` fails while any installed file changed after that commit, so refresh again after the last commit that touches an installed file (a new file in a component's `include` counts). Preserve existing commit messages and do not add attribution trailers to release commits, tags, pull requests, or release notes.

## Push and merge

These are maintainer actions after local preparation is reviewed:

1. Push a feature branch (for example `claude/package-2026-11-20`) to origin and open a pull request with `gh pr create --repo hoops-mccann-dev/Agentic-HOI4-Modding --base main`. Review the complete branch diff and require the manifest, bootstrap, runtime, size, and release-link checks to pass.
2. Merge the pull request. The **Publish HOI4 Agentic Setup manifest** workflow runs on source changes to `main`, computes exact Git blob evidence for the merged revision, and commits only `hoi4-mod-setup.manifest.json`. It guards against an advancing `main` and avoids a loop for manifest-only commits.
3. Confirm the bot manifest commit landed and the **Validate HOI4 Agentic Setup manifests** workflow passed. If branch protection blocks the bot push, permit the intended workflow through the repository's reviewed protection policy or generate and merge the manifest through a separate reviewed PR. Do not disable protections indiscriminately.
4. Test HOI4 Agentic Setup against the new remote manifest: select Claude Code and each compatibility runtime, inspect the install preview, install into a disposable mod, then check update/repair and both MCP registrations. No setup-app changes are assumed by this package release.

## GitHub Pages

In repository Settings ? Pages, choose **GitHub Actions** as the build source. The **Deploy documentation to GitHub Pages** workflow builds `docs/site/` with Jekyll and deploys on matching pushes to `main`; use its manual dispatch if needed. Confirm the environment URL, mobile layout, install instructions, catalog links, and screenshot links. The intended URL is `https://hoops-mccann-dev.github.io/Agentic-HOI4-Modding/`.

## Release archive and media

Choose a version tag after the generated manifest passes. Create the release from the manifest commit and attach `Agentic-HOI4-Modding.zip`. Build the ZIP from tracked files at that tag (for example `git archive --format=zip --output=Agentic-HOI4-Modding.zip <tag>`), including hidden runtime directories. Do not zip an entire working directory with caches, credentials, or untracked files. Test manual installation from the ZIP.

The README has no video embed or thumbnail; the YouTube badge links the channel. Video editing and delivery are separate from this package release; keep media outside Git. Verify the tracked screenshots used by README and Pages.

## Existing mod checkouts

The older OneDrive mod checkout is stale and must be updated separately after this package is released. Back up and commit local work, then use HOI4 Agentic Setup update/repair to migrate from Codex-first instructions and an older Agent Tools pin. Preserve custom project rules during instruction merges, generate Claude-based runtime projections, reinstall the manifest-pinned MCPs, and reconnect clients. Keep the preparation worktree and the old mod checkout separate until their local changes are reconciled.
