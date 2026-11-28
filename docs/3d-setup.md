# Set up the 3D workflow

This page gets your computer ready to turn a picture into an animated HOI4 unit. You do it once. Then follow the [3D quick start](3d-quick-start.md).

The setup installs everything the kit needs for this user only, with no administrator rights. Every download is pinned to one version and checked against its SHA-256 before it is used:

- **Blender 5.2.3** from blender.org, only when no Blender 5.1 or 5.2 is installed. An installed Blender 5.1 or 5.2 is used as it is.
- **The HOI4 mesh add-on** `io_pdx_mesh` 0.91 for that Blender. It reads and writes HOI4's `.mesh` and `.anim` files.
- **uv** 0.13.10, which runs the kit's Blender adapter from its committed lock file.
- **Three Python packages** (numpy, Pillow and SciPy) at the versions the kit is tested with.

You also need a free [Tripo](https://studio.tripo3d.ai) account. Tripo makes the model, the rig and the animations in your web browser, under your own sign-in. The kit needs no Tripo key and never types your password.

## What you need first

| | Windows 10 or 11 | macOS | Linux |
| --- | --- | --- | --- |
| Computer | 64-bit (x64 or Arm) | Apple Silicon (M1 or newer) | 64-bit x64 |
| Python | 3.11, 3.12 or 3.13 from [python.org](https://www.python.org/downloads/) | 3.11 to 3.13 (`brew install python@3.13`) | 3.11 to 3.13 from your package manager |
| Free disk | about 6 GB | about 6 GB | about 6 GB |
| Also | | | the desktop libraries below |

Python 3.14 is not supported yet, because the pinned SciPy has no build for it. Intel Macs are not supported, because Blender 5 has no Intel Mac build.

On Debian or Ubuntu, install the libraries Blender loads even without a screen:

```sh
sudo apt-get install libx11-6 libxi6 libxxf86vm1 libxfixes3 libxrender1 libxkbcommon0 libgl1 libsm6 libice6
```

On Fedora the same libraries are `libX11 libXi libXxf86vm libXfixes libXrender libxkbcommon mesa-libGL libSM libICE`.

## Windows

**With HOI4 Mod Setup.** Tick **3D models workflow**. Leave the Meshy key empty: Tripo needs none. Setup copies the 3D tools into your mod and runs the setup below for you. Then run the check in step 3.

**By hand,** in PowerShell, from your mod folder (the folder with `.tools` in it):

1. Install the Python packages:

   ```powershell
   py -3.13 -m pip install --user --require-hashes -r .tools/3d_pipeline/requirements.lock
   ```

2. Run the setup. The first run downloads about 400 MB when Blender is missing, so it can take a few minutes:

   ```powershell
   py -3.13 .tools/3d_pipeline/bootstrap_3d_workflow.py
   ```

3. Check the result:

   ```powershell
   py -3.13 .tools/3d_pipeline/doctor.py
   ```

## macOS and Linux

The 3D tools come with the kit. In HOI4 Mod Setup the 3D component is offered on Windows only for now, so on macOS and Linux run these commands from a terminal in your mod folder:

1. Make a Python environment for the kit and install the packages. macOS and most Linux systems refuse `pip install` outside one:

   ```sh
   python3.13 -m venv .venv
   . .venv/bin/activate
   pip install --require-hashes -r .tools/3d_pipeline/requirements.lock
   ```

2. Run the setup:

   ```sh
   python .tools/3d_pipeline/bootstrap_3d_workflow.py
   ```

3. Check the result:

   ```sh
   python .tools/3d_pipeline/doctor.py
   ```

Open a new terminal later? Run `. .venv/bin/activate` in the mod folder first. Where the 3D guides say `py -3.13`, type `python` inside that environment.

Where the setup puts Blender when it installs it:

| | Folder |
| --- | --- |
| Windows | `%LOCALAPPDATA%\Programs\Blender 5.2.3` |
| macOS | `~/Applications/Blender 5.2.3.app` |
| Linux | `~/.local/share/hoi4-kit/blender-5.2.3` |

uv goes to `%LOCALAPPDATA%\hoi4-kit` on Windows, `~/Library/Application Support/hoi4-kit` on macOS and `~/.local/share/hoi4-kit` on Linux.

## The check

`doctor.py` checks Python, the packages, Blender, the HOI4 mesh add-on, uv, the Blender adapter, the Tripo presets, the game folder and free disk space. It changes nothing and spends nothing. Every line says PASS, WARN or FAIL, and a FAIL line says how to fix it:

```text
PASS  python: Python 3.13.5
PASS  blender: Blender 5.2.3 at ...
FAIL  blender adapter: not set up for this folder
      fix: Run py -3.13 .tools/3d_pipeline/bootstrap_3d_workflow.py.
```

Run it again after each fix until it ends with "Ready for 3D units." Your agent runs it too when a 3D step fails.

## Choices

- **A particular Blender.** Set `BLENDER_EXE` to its executable before the setup. It must be Blender 5.1 or 5.2. The setup refuses any other version, because the HOI4 mesh add-on is checked only on those.
- **Your own uv.** Set `UV_EXE` to it before the setup.
- **The game folder.** The size checks compare your unit with vanilla's units. The setup looks in Steam's default folder. If your game is elsewhere, set `HOI4_GAME_ROOT` to its folder (in Steam, right-click the game, then Manage, then Browse local files) and run the setup again.
- **Meshy.** Only old Meshy jobs need a Meshy key. Without one the setup skips Meshy, which is all the Tripo route needs.

## When the setup fails

The setup stops at the first problem and prints one line that starts with `3D workflow setup blocked:` and says what to do.

| Message | Fix |
| --- | --- |
| `could not be downloaded from ...` | Check the internet connection, and any proxy or firewall that blocks blender.org or github.com. Run the setup again. Steps that finished are not repeated. |
| `failed its SHA-256 check` | The file changed on the way and was deleted. Run the setup again. If it fails twice, report it on the kit's issue page. |
| `does not start: error while loading shared libraries` | Linux only: install the libraries listed above. |
| `has no pinned blender build for this machine` | Your computer is not one of the supported kinds. Install Blender 5.1 or 5.2 yourself and set `BLENDER_EXE`. |
| `BLENDER_EXE points to Blender 4.x` | Point `BLENDER_EXE` at Blender 5.1 or 5.2, or unset it. |
| `uv sync --locked` fails | Delete `.tools/3d_pipeline/adapter/.venv` and run the setup again. |

## After an update of the kit

A kit update can change the Blender adapter. The adapter then refuses with "source closure changed ... rebootstrap" or "source checksum changed". Run the setup command again. It keeps what is already installed and only redoes the adapter.

The setup writes your machine's paths only into files that Git ignores (`config/runtime.json`, `config/dependencies.resolved.json`, `config/blender_hoi4_adapter.json`, `config/uv_executable.txt`) and into `.codex/config.toml`. Do not commit `.codex/config.toml` after the setup changed it.
