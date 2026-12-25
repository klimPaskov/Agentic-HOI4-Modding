"""A real 3D setup on a fresh machine, started the way HOI4 Agentic Setup starts it: a private copy of the script, `python -I` and only a
few environment variables. It downloads Blender, installs the two add-ons and runs a second time. For throwaway machines only."""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
# What the app passes on (add_safe_environment in its src-tauri/src/process.rs).
PASSED = ("PATH SystemRoot TEMP TMP TMPDIR HOME USERPROFILE SystemDrive HOMEDRIVE HOMEPATH APPDATA LOCALAPPDATA LANG LC_ALL "
          "BLENDER_EXE BLENDER_USER_RESOURCES DISPLAY XDG_RUNTIME_DIR XDG_DATA_HOME XDG_CONFIG_HOME XDG_CACHE_HOME").split()


def write_reviewed_config(mod: Path) -> None:
    """The client configuration with the Blender route, which the app writes before it starts the script."""
    spec = importlib.util.spec_from_file_location("bootstrap", KIT / ".tools/3d_pipeline/bootstrap_3d_workflow.py")
    bootstrap = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bootstrap)
    bootstrap.materialize_config(mod, None, with_meshy=False)
    bootstrap.verify_reviewed_config(mod, with_meshy=False)


def main() -> int:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        print("This installs Blender and its add-ons for the current user, so it runs only on a GitHub machine.")
        return 2
    work = Path(tempfile.mkdtemp(prefix="kit-3d-"))
    mod = work / "mods" / "fresh_mod"
    shutil.copytree(KIT / ".tools", mod / ".tools")
    write_reviewed_config(mod)
    private = work / "private.py"
    shutil.copyfile(KIT / ".tools/3d_pipeline/bootstrap_3d_workflow.py", private)
    environment = {name: os.environ[name] for name in PASSED if name in os.environ}
    if os.name != "nt":
        environment["PATH"] = "/usr/bin:/bin"
    # The app passes Windows paths in their long form.
    long = "\\\\?\\" if os.name == "nt" else ""
    command = [long + sys.executable, "-I", long + str(private), "--project-root", long + str(mod), "--verify-reviewed-config", "--quiet",
               "--motion-library"]
    if "--moved-profile" in sys.argv:
        # Blender on Windows ignores APPDATA and always writes to the real user folder, so a moved one must name Blender's folder too.
        moved = work / "profile"
        environment.update(APPDATA=str(moved / "config"), LOCALAPPDATA=str(moved / "data"), USERPROFILE=str(moved / "home"))
        for folder in ("config", "data", "home", "blender"):
            (moved / folder).mkdir(parents=True)
        if "--name-blender-folder" in sys.argv:
            environment["BLENDER_USER_RESOURCES"] = str(moved / "blender")
    for turn in ("first", "second"):
        done = subprocess.run(command, cwd=mod, env=environment, capture_output=True, encoding="utf-8", errors="replace", timeout=1800)
        print(f"--- {turn} run: exit {done.returncode}\n{done.stdout[-4000:]}\n{done.stderr[-8000:]}", flush=True)
        if done.returncode != 0:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
