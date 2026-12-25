# Set up the 3D workflow

This page gets your computer ready to turn a picture into an animated HOI4 unit. You do it once. Then follow the [3D quick start](3d-quick-start.md).

The setup installs everything the kit needs for this user only, with no administrator rights. Every download is pinned to one version and checked against its SHA-256 before it is used:

- **Blender 5.2.3** from blender.org, only when no Blender 5.1 or 5.2 is installed. An installed Blender 5.1 or 5.2 is used as it is.
- **The HOI4 mesh add-on** `io_pdx_mesh` 0.91 for that Blender. It reads and writes HOI4's `.mesh` and `.anim` files.
- **[HOI4 Blender Tools](https://github.com/hoopsmc/hoi4-blender-tools)** 0.1.0 for that Blender. You can open finished units with it, see them at map size, change them and export a copy. The kit also uses it to check every unit a second time. After the setup, restart Blender if it was open.
- **uv** 0.13.10, which runs the kit's Blender adapter from its committed lock file.
- **Three Python packages** (numpy, Pillow and SciPy) at the versions the kit is tested with.

You also need a Tripo account. The [Tripo referral link](https://studio.tripo3d.ai/?utm_source=creator_invite&utm_medium=linkcopy&utm_campaign=referral_landing_page&invite_code=WZ7AIS&uid=2251799817726814) gives sign-up benefits. Tripo makes the model, the rig and the animations. [Reaching Tripo](#reaching-tripo) explains the ways the kit can use it.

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

**With HOI4 Agentic Setup.** Tick **3D models workflow**. Its sub-steps are the humanoid motion library (ticked by default), the Tripo route (including Tripo Studio MCP for your coding client), and an optional Meshy key (leave it empty to use Tripo, which needs none). Setup copies the 3D tools into your mod and runs the setup below for you. Then run the check in step 3.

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

The 3D tools come with the kit. The workflow runs on Windows, Apple silicon Macs and Linux, and HOI4 Agentic Setup installs it on all three from 1.0.0 on. Intel Macs are not supported. These commands are the manual route, and also the fallback when Setup cannot run the step. Run them from a terminal in your mod folder:

A new Mac has no Python 3.13. Install it with [Homebrew](https://brew.sh) (`brew install python@3.13`), or without Homebrew through uv:

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
uv python install 3.13
```

With uv, make the environment in step 1 with `uv venv --python 3.13 .venv` and install the packages with `uv pip install --require-hashes -r .tools/3d_pipeline/requirements.lock`.

1. Make a Python environment for the kit and install the packages. macOS and most Linux systems refuse `pip install` outside one:

   ```sh
   python3.13 -m venv .venv
   . .venv/bin/activate
   pip install --require-hashes -r .tools/3d_pipeline/requirements.lock
   ```

2. Run the setup:

   ```sh
   python .tools/3d_pipeline/bootstrap_3d_workflow.py --motion-library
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

## Reaching Tripo

Tripo is the recommended provider. There are four ways to use it, and you can set up any of them. Your agent checks which one is ready before the first Tripo step, in this order, and tells you what to set up when none is:

| Route | What it needs | How it works |
| --- | --- | --- |
| Tripo Studio MCP (first choice) | A coding client with remote MCP and OAuth sign-in (Claude Code, Codex, Cursor, Antigravity, Gemini CLI, Claude desktop), and a personal Tripo Studio account | Tripo's own hosted MCP server. The agent calls Tripo's tools directly under your own sign-in, with no browser to drive and no key. It uses your Studio credits at the website's prices, except that each preset clip costs a retarget (about 10 credits) where the website applies presets for free. Models made this way do not appear in the website's asset list. See [Connect Tripo Studio MCP](#connect-tripo-studio-mcp). |
| Your Chrome, driven by the agent | Google Chrome, the Claude in Chrome extension, and you signed in to studio.tripo3d.ai in that Chrome | The agent clicks through Tripo for you, uploads your picture and saves the exports. In Chrome's settings, turn off "Ask where to save each file before downloading". |
| The Tripo website by hand | Any browser and a Tripo account | You click through Tripo with the card the kit writes, and the agent tells you each step. About ten minutes a model. |
| The Tripo API | Your own key from Tripo's API platform in `TRIPO_API_KEY` (billed separately from the website) | **Not recommended:** the API costs more credits than the website, and the client (`tripo/tripo_api.py`) has only been tested against recorded responses, never the live API. The agent uses it only when you choose it with `HOI4_TRIPO_ROUTE=api`, and only under a credit cap you approve. The model, rig and clips arrive as files, then the usual route goes on. |

Your agent never types your password. A free Tripo account can try the route. A paid plan gives private models, commercial use and enough credits for a roster.

To see which route is ready, run this on Windows:

```powershell
py -3.13 .tools/3d_pipeline/tripo/access_route.py
```

On macOS and Linux, inside the kit's Python environment:

```sh
python .tools/3d_pipeline/tripo/access_route.py
```

The script cannot see your client's live connections, so your agent checks the MCP itself first: it looks for Tripo's tools in its own tool list, makes one free read-only call, and passes the answer with `--mcp connected` or `--mcp missing`. Add `--probe-api` to check an API key against Tripo's free balance endpoint. To choose a route yourself, set `HOI4_TRIPO_ROUTE` to `mcp`, `chrome`, `by_hand` or `api`.

### Connect Tripo Studio MCP

Tripo hosts the server at `https://msapi.tripo3d.ai/mcp`. You add it to your coding client once, then sign in to Tripo in your browser. No key and no client ID are needed. Your agent may give you these lines, but it never signs in for you.

| Client | Add the server | Then |
| --- | --- | --- |
| Claude Code (terminal, desktop app, IDE) | `claude mcp add --transport http --scope user tripo https://msapi.tripo3d.ai/mcp` | `claude mcp login tripo` in the same terminal, before you start the session, then sign in to Tripo and press **Allow access** (see below for signing in during a session) |
| Codex | `codex mcp add tripo --url https://msapi.tripo3d.ai/mcp` | `codex mcp login tripo`, sign in, then open a new session |
| Cursor | a `"tripo": {"url": "https://msapi.tripo3d.ai/mcp"}` entry inside `mcpServers` in `~/.cursor/mcp.json`, keeping your other entries | **Customize**, **MCPs**, **Authenticate** for tripo |
| Google Antigravity | a `"tripo": {"serverUrl": "https://msapi.tripo3d.ai/mcp"}` entry inside `mcpServers` in `~/.gemini/config/mcp_config.json` | **Customizations**, **Installed**, **MCP Servers**, **Authenticate** |
| Gemini CLI | a `"tripo": {"httpUrl": "https://msapi.tripo3d.ai/mcp"}` entry inside `mcpServers` in `~/.gemini/settings.json` | `/mcp auth tripo` in a session |
| Claude desktop or claude.ai chat | **Settings**, **Connectors**, **Add custom connector** with the URL, OAuth Client ID left empty | sign in when asked |

**When to sign in (Claude Code).** Add the server and run `claude mcp login tripo` before you start the session that makes the model. A session started after the sign-in has Tripo's tools at once. When you sign in during a session that is already running, type `/mcp`, pick tripo, choose **Authenticate** and sign in, then choose **Reconnect** if its tools do not show. If the agent still does not list `tripo_get_model_task`, close the session and start it again with `claude --continue`, which keeps the conversation. A server added from another terminal while a session runs needs that restart too. Where no browser opens (WSL, SSH, a Linux machine without a desktop), `claude mcp login tripo --no-browser` prints the sign-in address: open it in your browser, sign in, and paste the address the browser ends on back into the terminal.

The same lines are in `.tools/3d_pipeline/config/tripo_mcp.json`. When your HOI4 Agentic Setup offers a Tripo MCP sub-step, it adds the entry for you. Then check the connection without spending anything: ask your agent to list your Tripo model tasks with the Tripo tools. An empty list is fine for a new account. A sign-in lasts 30 days and renews while you use it. If the sign-in page fails behind a company proxy or an antivirus that inspects HTTPS, try another network. Tripo's own guide and its optional skill are at [Tripo Studio MCP](https://github.com/Tripo-Developer/Tripo-Studio-MCP). The kit does not need that skill.

What the MCP route does not do, and where those steps stay:

- **The 3D-ready picture.** The MCP has no image tool. Make the picture in Tripo's image tool on the website or with your own image tool, then the agent uploads it.
- **Free preset clips.** Each preset clip is a paid retarget on the MCP. The agent tries one candidate per role unless you agree to more, and it shows the MCP total beside the website total before the first paid call. To use the free presets, run that unit on the website instead.
- **The Agentic Canvas and the credit balance** stay on the website. The MCP has no balance tool, so the job's ledger records Tripo's reference price for each call. Compare it once with **Usage History** on Studio's **Membership** page.
- **One route per unit.** Models made through the MCP never appear on the website, and website models are not visible to the MCP. A unit stays on the route it started on.
- **Plans.** Free accounts can use the MCP with their own credits, but Smart Mesh, segmentation and multiview models need a paid plan there, and free trials and free retries do not apply. Team accounts are not supported yet.

**Meshy** is a fully supported provider for every kind of model, and only Meshy jobs need a Meshy key. Make a Meshy account with the [Meshy referral link](https://www.meshy.ai/?utm_source=meshy&utm_medium=referral-program&utm_content=PDYWQV&share_type=invite-friends). Tripo is recommended because it gives better, more reliable results and is tested more.

## The check

`doctor.py` checks Python, the packages, Blender, both HOI4 add-ons, uv, the Blender adapter, the Tripo presets, the game folder, free disk space and which Tripo route is ready. It changes nothing and spends nothing. Every line says PASS, WARN, FAIL or INFO, and a FAIL line says how to fix it:

```text
PASS  python: Python 3.13.5
PASS  blender: Blender 5.2.3 at ...
FAIL  blender adapter: not set up for this folder
      fix: Run py -3.13 .tools/3d_pipeline/bootstrap_3d_workflow.py.
```

The fix lines name the command for your system: `py -3.13` on Windows, `python` inside the kit's Python environment on macOS and Linux.

Run it again after each fix until it ends with "Ready for 3D units." Your agent runs it too when a 3D step fails.

## Choices

- **A particular Blender.** Set `BLENDER_EXE` to its executable before the setup. It must be Blender 5.1 or 5.2. The setup refuses any other version, because the HOI4 mesh add-on is checked only on those.
- **Your own uv.** Set `UV_EXE` to it before the setup.
- **The game folder.** The size checks compare your unit with vanilla's units. The kit finds the game in your Steam libraries. If it is elsewhere, set `HOI4_GAME_DIR` to its folder (in Steam, right-click the game, then Manage, then Browse local files), or record it once with `.tools/check.py setup --save-game-dir <folder>`, and run the setup again.
- **Meshy.** Only Meshy jobs need a Meshy key (account through the [Meshy referral link](https://www.meshy.ai/?utm_source=meshy&utm_medium=referral-program&utm_content=PDYWQV&share_type=invite-friends)). Without a key the setup skips Meshy, which is all the Tripo route needs.

## When the setup fails

The setup stops at the first problem and prints one line that starts with `3D workflow setup blocked:` and says what to do.

| Message | Fix |
| --- | --- |
| `could not be downloaded from ...` | Check the internet connection, and any proxy or firewall that blocks blender.org or github.com. Run the setup again. Steps that finished are not repeated. |
| `failed its SHA-256 check` | The file changed on the way and was deleted. Run the setup again. If it fails twice, report it on the kit's issue page. |
| `does not start: error while loading shared libraries` | Linux only: install the libraries listed above. |
| `has no pinned blender build for this machine` | Your computer is not one of the supported kinds. Install Blender 5.1 or 5.2 yourself and set `BLENDER_EXE`. |
| `BLENDER_EXE points to Blender 4.x` | Point `BLENDER_EXE` at Blender 5.1 or 5.2, or unset it. |
| `Another 3D job of the kit is still using Blender` | Let the other job finish or close it, then run the setup again. |
| `did not install` or `did not switch on HOI4 Blender Tools` | Close Blender, then run the setup again. |
| `The disk is full` | Free about 6 GB on that drive, then run the setup again. |
| `A file is in use or access to it was refused` | Close Blender, wait a minute for your antivirus program to finish, then run the setup again. |
| `uv sync --locked` fails | Delete `.tools/3d_pipeline/adapter/.venv` and run the setup again. |

## Your unit's job file

Every unit has an entry in a job file, `3d_jobs.json`. You never write it by hand. When you pick a type, the agent runs `tripo/new_job.py`, which writes the unit's entry from the preset: its type, anatomy, references, Tripo settings, checks and credit cap. Keep one job file per feature of your mod, for example `docs/plans/<feature>/3d_jobs.json`. Every later step names it with `--jobs-config`. The unit's own files (the inbox for Tripo exports, the Blender stage and the review) go to the unit's job folder under `docs/assets/`, and the finished `.mesh` and `.anim` files go to `gfx/models/units/`. [3D units](3d-units.md) walks through each step.

The kit ships no sample model, so the first run starts from your own picture and a Tripo model.

## After an update of the kit

A kit update can change the Blender adapter. The adapter then refuses with "source closure changed ... rebootstrap" or "source checksum changed". Run the setup command again. It keeps what is already installed and only redoes the adapter.

The setup writes your machine's paths only into files that Git ignores (`config/runtime.json`, `config/dependencies.resolved.json`, `config/blender_hoi4_adapter.json`, `config/uv_executable.txt`) and into `.codex/config.toml`. Do not commit `.codex/config.toml` after the setup changed it.
