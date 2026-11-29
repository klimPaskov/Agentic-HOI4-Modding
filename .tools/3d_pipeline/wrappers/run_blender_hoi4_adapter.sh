#!/bin/sh
# Start the repository-owned Blender HOI4 adapter on macOS and Linux. The Windows twin is run_blender_hoi4_adapter.cmd.
set -eu
PIPELINE_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
ADAPTER_ROOT="$PIPELINE_ROOT/adapter"
HOI4_3D_CONFIG="$PIPELINE_ROOT/config/blender_hoi4_adapter.json"
export HOI4_3D_CONFIG
UV_EXE=${UV_EXE:-}
if [ -z "$UV_EXE" ] && [ -f "$PIPELINE_ROOT/config/uv_executable.txt" ]; then
  UV_EXE=$(head -n 1 "$PIPELINE_ROOT/config/uv_executable.txt")
fi
if [ -z "$UV_EXE" ]; then
  UV_EXE=$(command -v uv || true)
fi
if [ -z "$UV_EXE" ] || [ ! -x "$UV_EXE" ]; then
  echo "uv is required for the repository-owned Blender HOI4 adapter. Run bootstrap_3d_workflow.py, which installs it." >&2
  exit 3
fi
if [ ! -f "$ADAPTER_ROOT/pyproject.toml" ]; then
  echo "Blender HOI4 adapter project is missing: $ADAPTER_ROOT" >&2
  exit 4
fi
if [ ! -f "$HOI4_3D_CONFIG" ]; then
  echo "Generated Blender HOI4 adapter config is missing. Run bootstrap_3d_workflow.py first." >&2
  exit 5
fi
exec "$UV_EXE" --directory "$ADAPTER_ROOT" run --locked python -m hoi4_blender_mcp "$@"
